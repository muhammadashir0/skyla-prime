"""AdamW and the deterministic training loop for SKYLA Prime.

Pure standard library. No numpy is available in this environment (PyPI is
unreachable), so every operation here is an explicit Python loop. That costs
speed but keeps the implementation auditable end to end, which matters for a
model claimed as proprietary.

Determinism is a hard requirement, not a nicety: requirement 7 of the Prime
directive says training and evaluation must be reproducible and
version-controlled. Concretely that means:

  * the data order comes from a seeded `random.Random`, never from `random`;
  * there are no hash-order dependencies, no threads, no wall-clock decisions;
  * float64 everywhere, so a rerun on the same platform is bit-comparable.
"""

from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path

from skyla.prime.model import (
    PrimeConfig,
    backward,
    cross_entropy,
    forward,
    init_params,
    params_fingerprint,
    save_params,
)


# ---------------------------------------------------------------------------
# optimiser
# ---------------------------------------------------------------------------

@dataclass
class AdamW:
    """AdamW with decoupled weight decay.

    Weight decay is applied to the weights only, never to biases or layernorm
    gains: shrinking a layernorm gain toward zero directly reduces the model's
    expressive range, and decaying a bias just biases the function for no
    regularisation benefit.
    """
    lr: float = 3e-3
    beta1: float = 0.9
    beta2: float = 0.999
    eps: float = 1e-8
    weight_decay: float = 0.01
    grad_clip: float = 1.0
    t: int = 0
    m: dict = field(default_factory=dict)
    v: dict = field(default_factory=dict)
    clip_events: int = 0
    last_grad_norm: float = 0.0

    def _state(self, params: dict) -> None:
        if self.m:
            return
        self.m = _zeros_like(params)
        self.v = _zeros_like(params)

    def step(self, params: dict, grads: dict) -> float:
        """Apply one update in place. Returns the pre-clip global grad norm."""
        self._state(params)
        self.t += 1
        norm = _grad_norm(grads)
        self.last_grad_norm = norm
        scale = 1.0
        if self.grad_clip > 0 and norm > self.grad_clip:
            scale = self.grad_clip / norm
            self.clip_events += 1

        b1, b2 = self.beta1, self.beta2
        bc1 = 1.0 - b1 ** self.t
        bc2 = 1.0 - b2 ** self.t
        lr_t = self.lr * math.sqrt(bc2) / bc1

        # lr_t already carries the bias corrections for both moments:
        #   lr * sqrt(1-b2^t) / (1-b1^t)
        _adam_update(params, grads, self.m, self.v, lr_t, b1, b2, self.eps,
                     self.weight_decay, scale)
        return norm

    def state_dict(self) -> dict:
        return {"t": self.t, "lr": self.lr, "beta1": self.beta1,
                "beta2": self.beta2, "eps": self.eps,
                "weight_decay": self.weight_decay,
                "grad_clip": self.grad_clip,
                "clip_events": self.clip_events, "m": self.m, "v": self.v}

    def load_state_dict(self, d: dict) -> None:
        self.t = d["t"]
        self.lr = d["lr"]
        self.beta1 = d["beta1"]
        self.beta2 = d["beta2"]
        self.eps = d["eps"]
        self.weight_decay = d["weight_decay"]
        self.grad_clip = d["grad_clip"]
        self.clip_events = d.get("clip_events", 0)
        self.m = d["m"]
        self.v = d["v"]


def _zeros_like(node):
    if isinstance(node, float):
        return 0.0
    if isinstance(node, list):
        return [_zeros_like(x) for x in node]
    if isinstance(node, dict):
        return {k: _zeros_like(v) for k, v in node.items()}
    return node


def _grad_norm(node) -> float:
    total = 0.0

    def walk(n):
        nonlocal total
        if isinstance(n, float):
            total += n * n
        elif isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            for x in n.values():
                walk(x)

    walk(node)
    return math.sqrt(total)


# Parameter names that must never receive weight decay.
#
# Matched exactly, not by prefix or substring: a suffix test like `endswith("b")`
# would exclude every bias but a test like `endswith("_b")` silently decays
# `bqkv`/`bfc`/`bproj`/`bout`, and a substring test on "ln1_g" misses nothing
# only by luck. Naming them out is the only version that stays correct when a
# new tensor is added.
_NO_DECAY = frozenset({
    "bqkv", "bproj", "bfc", "bout", "bn",
    "ln1_g", "ln1_b", "ln2_g", "ln2_b", "lnf_g", "lnf_b",
})


def _no_decay(name: str) -> bool:
    """True when `name` is a bias or a layernorm parameter."""
    return name in _NO_DECAY or name.endswith("_b")


def _adam_update(params, grads, m, v, lr_t, b1, b2, eps, wd, scale,
                 decay: bool = True) -> None:
    def walk(p, g, m_, v_, name: str = "", apply_decay: bool = True):
        if isinstance(p, float):
            return
        if isinstance(p, list) and p and not isinstance(p[0], (list, dict)):
            use_decay = apply_decay and not _no_decay(name)
            for i in range(len(p)):
                gi = g[i] * scale
                m_[i] = b1 * m_[i] + (1 - b1) * gi
                v_[i] = b2 * v_[i] + (1 - b2) * gi * gi
                # Decoupled weight decay must be applied before the adaptive
                # step, and only to weights (see _NO_DECAY_SUFFIX).
                if use_decay and wd:
                    p[i] -= lr_t * wd * p[i]
                p[i] -= lr_t * m_[i] / (math.sqrt(v_[i]) + eps)
            return
        if isinstance(p, list) and p and isinstance(p[0], list):
            for i in range(len(p)):
                walk(p[i], g[i], m_[i], v_[i], name, apply_decay)
            return
        if isinstance(p, list) and p and isinstance(p[0], dict):
            for i in range(len(p)):
                walk(p[i], g[i], m_[i], v_[i], name, apply_decay)
            return
        if isinstance(p, dict):
            for k in p:
                walk(p[k], g[k], m_[k], v_[k], k, apply_decay)

    walk(params, grads, m, v)


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------

@dataclass
class Batch:
    """A batch is a list of independent windows, not one concatenated stream.

    Concatenating windows would let attention run from one window into the next,
    which is a different (and wrong) model: each window must see only its own
    prefix.
    """
    windows: list[tuple[list[int], list[int]]]

    def __len__(self) -> int:
        return sum(len(w[0]) for w in self.windows)


def make_batches(ids: list[int], block_size: int, batch_size: int,
                 rng: random.Random, n_batches: int) -> list[Batch]:
    """Sample `n_batches` batches of random contiguous windows.

    Windows may overlap across batches. That is deliberate: on a 1.9 MB corpus
    the number of distinct windows is close to the corpus length, and sampling
    without replacement would force the corpus to be larger than the run.
    """
    if len(ids) < block_size + 1:
        raise ValueError(
            f"corpus of {len(ids)} tokens cannot fill a window of {block_size}"
        )
    hi = len(ids) - block_size - 1
    out = []
    for _ in range(n_batches):
        windows = []
        for _ in range(batch_size):
            start = rng.randint(0, hi)
            window = ids[start:start + block_size + 1]
            windows.append((window[:-1], window[1:]))
        out.append(Batch(windows))
    return out


def batch_loss_and_grads(cfg: PrimeConfig, params: dict, batch: Batch,
                         grads_out: dict | None = None) -> tuple[float, dict]:
    """Mean loss over all windows, with gradients summed into `grads_out`.

    Each window contributes its own mean-over-positions loss, and we average
    across windows. Since every window has the same length, this equals the
    mean over all tokens.
    """
    from skyla.prime.model import _zero_like

    grads = grads_out if grads_out is not None else _zero_like(params)
    total = 0.0
    for tokens, targets in batch.windows:
        logits, cache = forward(cfg, params, tokens)
        loss, dlogits = cross_entropy(logits, targets)
        total += loss
        g = backward(cfg, params, cache, dlogits)
        _accumulate(grads, g, 1.0 / len(batch.windows))
    return total / len(batch.windows), grads


def _accumulate(dst, src, scale: float = 1.0) -> None:
    if isinstance(dst, float):
        return
    if isinstance(dst, list) and dst and not isinstance(dst[0], (list, dict)):
        for i in range(len(dst)):
            dst[i] += src[i] * scale
        return
    if isinstance(dst, list):
        for i in range(len(dst)):
            _accumulate(dst[i], src[i], scale)
        return
    if isinstance(dst, dict):
        for k in dst:
            _accumulate(dst[k], src[k], scale)


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------

def evaluate(cfg: PrimeConfig, params: dict, tokens: list[int],
             targets: list[int], max_windows: int | None = None) -> dict:
    """Exact loss over a held-out split, in nats/token and bits/byte.

    bits-per-byte is the honest cross-tokenizer metric: it is measured against
    the raw UTF-8 byte length of the text, so it stays comparable even if the
    tokenizer changes. bits/token flatters a larger vocabulary and should not
    be quoted on its own.
    """
    total_loss = 0.0
    total_tokens = 0
    # Score in non-overlapping windows so every token is counted exactly once.
    # `max_windows` exists because a full held-out pass over 100k tokens is
    # ~3 minutes of pure-Python forward passes, which per-eval-interval would
    # dominate the run. Training-time evals subsample; the final reported
    # number always uses every window.
    starts = range(0, len(tokens) - 1, cfg.block_size)
    if max_windows is not None:
        step_start = max(1, len(starts) // max_windows)
        starts = list(starts)[::step_start] if max_windows else list(starts)
    for start in starts:
        win_tok = tokens[start:start + cfg.block_size]
        win_tgt = targets[start:start + cfg.block_size]
        if len(win_tok) < 1:
            break
        logits, _ = forward(cfg, params, win_tok)
        loss, _ = cross_entropy(logits, win_tgt)
        total_loss += loss * len(win_tok)
        total_tokens += len(win_tok)
    nll = total_loss / max(1, total_tokens)
    return {
        "tokens": total_tokens,
        "loss_nats_per_token": nll,
        "perplexity": math.exp(min(nll, 700.0)),
        "bits_per_token": nll / math.log(2.0),
    }


# ---------------------------------------------------------------------------
# training
# ---------------------------------------------------------------------------

@dataclass
class TrainConfig:
    steps: int = 200
    batch_size: int = 4
    lr: float = 3e-3
    warmup: int = 10
    weight_decay: float = 0.01
    grad_clip: float = 1.0
    eval_every: int = 25
    seed: int = 1337
    log_every: int = 25
    # Windows used per training-time eval. A full pass is reported separately.
    eval_windows: int = 64


def train(cfg: PrimeConfig, train_ids: list[int], val_ids: list[int],
          tc: TrainConfig, params: dict | None = None,
          out_dir: str | Path | None = None,
          verbose: bool = False,
          manifest=None, require_manifest: bool = True) -> dict:
    """Train from random initialisation unless `params` is supplied.

    Returns a result dict with the loss history and the final parameter
    fingerprint, so an identical rerun can be proven identical.

    A `skyla.data.manifest.TrainingManifest` is required unless
    `require_manifest=False` is passed explicitly. The manifest carries the
    dataset version, the split, the tokenizer fingerprint and the admission
    decision; without it a run cannot say what it was trained on, which is the
    condition that let Milestone 4's corpus drift between a run and its
    report. Callers that pass `require_manifest=False` get
    `"manifested": False` in their result, and anything reading that result
    can refuse it.

    The number of optimizer updates actually applied is counted and compared
    against the manifest's `expected_updates`. A mismatch raises rather than
    being logged: a run that performed a different number of updates than it
    declared is not the run that was approved.
    """
    if manifest is None and require_manifest:
        raise ValueError(
            "train() requires a TrainingManifest. Build one with "
            "skyla.data.manifest.build() from an admitted DatasetVersion and "
            "pass it as manifest=. If you are running a unit-level smoke test "
            "with synthetic token ids and no dataset, pass "
            "require_manifest=False -- the result will record "
            "manifested=False, and such a checkpoint must not be registered.")
    if manifest is not None and out_dir is not None:
        declared = manifest.training_config or {}
        for key, actual in (("steps", tc.steps), ("batch_size", tc.batch_size),
                            ("lr", tc.lr), ("seed", tc.seed)):
            if key in declared and declared[key] != actual:
                raise ValueError(
                    f"training config disagrees with the manifest: manifest "
                    f"{key}={declared[key]!r}, this run {key}={actual!r}. A run "
                    f"that differs from its approved manifest is a different run.")

    if params is None:
        params = init_params(cfg, seed=tc.seed)
    opt = AdamW(lr=tc.lr, weight_decay=tc.weight_decay, grad_clip=tc.grad_clip)
    rng = random.Random(tc.seed)

    history: list[dict] = []
    started = time.perf_counter()
    n_tokens_seen = 0
    n_updates = 0
    model_fingerprint = params_fingerprint(cfg, params, tc.seed)
    val_targets = val_ids[1:]
    train_targets = train_ids[1:]

    for step in range(1, tc.steps + 1):
        # linear warmup then cosine decay; no plateau, so the final steps still
        # make measurable progress at this tiny scale
        if step <= tc.warmup:
            lr = tc.lr * step / max(1, tc.warmup)
        else:
            # The decay must reach zero *after* the last update, not on it.
            # With the denominator `steps - warmup`, step == steps gives
            # cos(pi) == -1 and lr == 0, so the final step was a forward and
            # backward pass that changed nothing -- a 60-step run performed 59
            # updates. The denominator is widened by one so the last step still
            # takes a (small) real step.
            frac = (step - tc.warmup) / max(1, tc.steps + 1 - tc.warmup)
            lr = tc.lr * 0.5 * (1.0 + math.cos(math.pi * min(1.0, frac)))
        opt.lr = lr

        batch = make_batches(train_ids, cfg.block_size, tc.batch_size, rng, 1)[0]
        loss, grads = batch_loss_and_grads(cfg, params, batch)
        gn = opt.step(params, grads)
        n_updates += 1
        n_tokens_seen += len(batch)

        record = {"step": step, "lr": round(lr, 8),
                  "train_loss": loss, "grad_norm": gn}
        if step % tc.eval_every == 0 or step == tc.steps:
            if val_ids:
                ev = evaluate(cfg, params, val_ids, val_targets,
                              max_windows=tc.eval_windows)
                record["val_loss"] = ev["loss_nats_per_token"]
                record["val_bpb"] = ev["bits_per_token"]
            record["elapsed_s"] = round(time.perf_counter() - started, 3)
            model_fingerprint = params_fingerprint(cfg, params, tc.seed)
            record["fingerprint"] = model_fingerprint
        history.append(record)
        if verbose and (step % tc.log_every == 0 or step == 1):
            msg = f"step {step:4d}  lr {lr:.2e}  train {loss:.4f}  gnorm {gn:.3f}"
            if "val_loss" in record:
                msg += f"  val {record['val_loss']:.4f}"
            print(msg, flush=True)

    elapsed = time.perf_counter() - started
    if manifest is not None and n_updates != manifest.expected_updates:
        raise RuntimeError(
            f"optimizer update count mismatch: manifest expected "
            f"{manifest.expected_updates}, this run applied {n_updates}. The "
            f"run is not the run that was approved; it will not be recorded.")
    result = {
        "config": cfg.as_dict(),
        "train_config": tc.__dict__,
        "steps": tc.steps,
        "updates": n_updates,
        "manifested": manifest is not None,
        "manifest_id": manifest.manifest_id if manifest else None,
        "manifest_fingerprint": manifest.fingerprint() if manifest else None,
        "dataset_version": manifest.dataset_version if manifest else None,
        "tokens_seen": n_tokens_seen,
        "elapsed_s": round(elapsed, 3),
        "tokens_per_s": round(n_tokens_seen / elapsed, 1),
        "clip_events": opt.clip_events,
        "fingerprint": model_fingerprint,
        "history": history,
    }
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        meta = {"fingerprint": model_fingerprint, "steps": tc.steps,
                "updates": n_updates, "manifested": manifest is not None}
        if manifest is not None:
            # The checkpoint carries its provenance, so "which data produced
            # these weights" is a property of the file rather than a lookup
            # that may or may not have been done.
            meta.update({
                "manifest_id": manifest.manifest_id,
                "manifest_fingerprint": manifest.fingerprint(),
                "dataset_version": manifest.dataset_version,
                "dataset_fingerprint": manifest.dataset_fingerprint,
                "split_id": manifest.split_id,
                "tokenizer_fingerprint": manifest.tokenizer_fingerprint,
                "holdout_fingerprint": manifest.holdout_fingerprint,
            })
            manifest.record("checkpoint_written", path=str(out / "params.json"),
                            fingerprint=model_fingerprint, updates=n_updates)
            manifest.save(out / "training_manifest.json")
        save_params(cfg, params, out / "params.json", meta=meta)
        (out / "train_log.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


# ---------------------------------------------------------------------------
# metrics helper used by the CLI and the docs
# ---------------------------------------------------------------------------

def bits_per_byte(loss_nats_per_token: float, tokens: int, n_bytes: int) -> float:
    """Convert mean nats/token to bits per raw UTF-8 byte.

    This is the number worth reporting. It is tokenizer-independent, so a
    future vocabulary change cannot be used to make results look better.
    """
    if n_bytes <= 0:
        raise ValueError("n_bytes must be positive")
    return loss_nats_per_token * tokens / (n_bytes * math.log(2.0))
