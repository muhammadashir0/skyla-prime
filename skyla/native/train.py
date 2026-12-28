"""Training loop: optimizer, schedule, checkpointing, determinism.

Optimizer choice, measured
--------------------------
SGD with momentum rather than Adam. The reasoning is in ``M14_TRAINING.md``; the
short version is that Adam's two moment buffers add 2x parameter memory and an
optimizer whose benefit at 583K parameters on 3.6 MB of text cannot be
demonstrated inside a two-hour budget, while every extra multiply counts at
91 MFLOPS. SGD+momentum is implemented here with the same interface Adam would
need, so the choice is reversible.

Determinism
-----------
No wall-clock, no thread pools, no set iteration in any code path that affects
numbers. Every random draw comes from a ``random.Random(seed)`` instance created
in a known order. ``check_determinism`` is the test that pins this: two runs of
the same config must produce bit-identical losses and identical final weights.

Checkpoint format
-----------------
JSON. Weights are float64 round-tripped through ``repr``, which Python guarantees
to be exact for float64, so save/restore is lossless rather than approximately
lossless. A JSON checkpoint of 583K parameters is about 12 MB, which is large for
Git and is therefore gitignored; the tracked artifact is the metadata in
``skyla/native/checkpoints/registry.json`` plus a SHA-256 of the weight file.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .model import NativeModel, Param

CHECKPOINT_SCHEMA = "skyla-native-ckpt-v1"


# ------------------------------------------------------------------ optimizer
class SGD:
    """Stochastic gradient descent with momentum and optional Nesterov.

    Reference implementation for comparison, deliberately written in the form
    from Sutskever et al. (2013):

        v = mu * v - lr * g
        theta += v

    with the Nesterov variant using ``theta + mu * v`` as the lookahead point.
    ``tests/native/test_native_train.py`` compares this against an independently written
    scalar reference on a quadratic with a known optimum.
    """

    def __init__(self, model: NativeModel, lr: float = 0.1,
                 momentum: float = 0.9, nesterov: bool = False,
                 weight_decay: float = 0.0):
        self.model = model
        self.lr = lr
        self.momentum = momentum
        self.nesterov = nesterov
        self.weight_decay = weight_decay
        self.velocity: dict[str, object] = {}
        for name, p in model.params.items():
            self.velocity[name] = _zeros_like(p.data)

    def step(self, clip: float | None = None) -> float:
        """Apply one update. Returns the gradient norm *before* clipping."""
        norm = self.model.grad_norm()
        scale = 1.0
        if clip is not None and norm > clip:
            scale = clip / (norm + 1e-12)
        mu = self.momentum
        lr = self.lr
        for name, p in self.model.params.items():
            v = self.velocity[name]
            g = p.grad
            data = p.data
            if isinstance(data[0], list):
                for i in range(len(data)):
                    di, gi, vi = data[i], g[i], v[i]
                    for j in range(len(di)):
                        grad = gi[j] * scale
                        if self.weight_decay:
                            grad += self.weight_decay * di[j]
                        vi[j] = mu * vi[j] - lr * grad
                        di[j] += (mu * vi[j] - lr * grad) if self.nesterov else vi[j]
            else:
                for i in range(len(data)):
                    grad = g[i] * scale
                    if self.weight_decay:
                        grad += self.weight_decay * data[i]
                    v[i] = mu * v[i] - lr * grad
                    data[i] += (mu * v[i] - lr * grad) if self.nesterov else v[i]
        return norm

    def state_dict(self) -> dict:
        return {"lr": self.lr, "momentum": self.momentum,
                "nesterov": self.nesterov,
                "weight_decay": self.weight_decay,
                "velocity": self.velocity}

    def load_state_dict(self, state: dict) -> None:
        self.lr = state["lr"]
        self.momentum = state["momentum"]
        self.nesterov = state["nesterov"]
        self.weight_decay = state["weight_decay"]
        self.velocity = state["velocity"]


# ------------------------------------------------------------------- schedule
def lr_at(step: int, base_lr: float, warmup: int, total: int,
          schedule: str = "cosine", min_ratio: float = 0.1) -> float:
    """Learning rate at ``step`` (0-indexed).

    ``warmup`` steps of linear ramp, then the named decay to
    ``base_lr * min_ratio``. Warmup exists because the first updates on a random
    network with momentum 0.9 can be large; the decay exists because a constant
    rate late in training oscillates instead of settling.
    """
    if total <= 0:
        raise ValueError("total must be positive")
    if step < warmup:
        return base_lr * (step + 1) / max(1, warmup)
    progress = (step - warmup) / max(1, total - warmup)
    progress = min(1.0, max(0.0, progress))
    if schedule == "constant":
        return base_lr
    if schedule == "linear":
        return base_lr * (1.0 - progress * (1.0 - min_ratio))
    if schedule == "cosine":
        return base_lr * (min_ratio + (1.0 - min_ratio)
                          * 0.5 * (1.0 + math.cos(math.pi * progress)))
    raise ValueError(f"unknown schedule {schedule!r}")


# --------------------------------------------------------------------- config
@dataclass
class TrainConfig:
    vocab_size: int = 512
    d_model: int = 64
    n_layer: int = 3
    ctx: int = 128
    seed: int = 1337
    batch_size: int = 8
    steps: int = 500
    lr: float = 0.05
    warmup: int = 50
    schedule: str = "cosine"
    min_lr_ratio: float = 0.1
    momentum: float = 0.9
    nesterov: bool = False
    weight_decay: float = 0.0
    clip: float = 1.0
    eval_every: int = 50
    eval_batches: int = 10

    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:16]


# ------------------------------------------------------------------- batching
def make_batches(ids: list[int], ctx: int, batch_size: int, seed: int,
                 steps: int, start_step: int = 0):
    """Yield ``(tokens, targets)`` deterministically.

    Windows start at position multiples of ``ctx`` so that every token of the
    split is used once per epoch and no window straddles the end. The order of
    windows is shuffled per epoch with a generator seeded from
    ``(seed, epoch)``, so resuming from a checkpoint reproduces the same order.
    """
    n_windows = (len(ids) - 1) // ctx
    if n_windows <= 0:
        raise ValueError("split too short for one context window")
    per_epoch = max(1, n_windows // batch_size)
    for step in range(start_step, start_step + steps):
        epoch, within = divmod(step, per_epoch)
        rng = random.Random(seed * 1_000_003 + epoch)
        order = list(range(n_windows))
        rng.shuffle(order)
        chosen = order[(within * batch_size) % n_windows:][:batch_size]
        if len(chosen) < batch_size:                     # wrap
            chosen += order[:batch_size - len(chosen)]
        toks, tgts = [], []
        for w in chosen:
            start = w * ctx
            seq = ids[start:start + ctx + 1]
            toks.append(seq[:-1])
            tgts.append(seq[1:])
        yield toks, tgts


# ---------------------------------------------------------------- evaluation
def evaluate(model: NativeModel, ids: list[int], ctx: int,
             max_batches: int = 10, batch_size: int = 8,
             seed: int = 0) -> dict:
    """Evaluate loss on a token split. Does not touch any parameter."""
    n_windows = (len(ids) - 1) // ctx
    if n_windows <= 0:
        raise ValueError("split too short to evaluate")
    rng = random.Random(seed)
    order = list(range(n_windows))
    rng.shuffle(order)
    take = order[:max_batches * batch_size]
    total_loss = 0.0
    total_tokens = 0
    total_bytes = 0
    for w in take:
        start = w * ctx
        seq = ids[start:start + ctx + 1]
        loss, _l, _c = model.forward(seq[:-1], seq[1:])
        total_loss += loss * ctx
        total_tokens += ctx
    mean_loss = total_loss / total_tokens
    return {
        "loss": mean_loss,
        "bits_per_token": mean_loss / math.log(2.0),
        "tokens": total_tokens,
    }


def bits_per_byte(loss_per_token: float, bytes_per_token: float) -> float:
    """Convert a per-token cross-entropy into bits per byte.

    ``bits/byte = (loss_nats / ln 2) / bytes_per_token``.

    Bits per byte is the only metric in this report that can be compared across
    tokenizers. Loss per token is **not** comparable between a BPE model and a
    byte baseline: they have different denominators, and the byte model's
    "token" is one byte while the BPE model's is 1.76. Every table in the report
    states which denominator it uses.
    """
    if bytes_per_token <= 0:
        raise ValueError("bytes_per_token must be positive")
    return (loss_per_token / math.log(2.0)) / bytes_per_token


# ------------------------------------------------------------------ checkpoint
def save_checkpoint(path: str | Path, model: NativeModel, opt: SGD,
                    cfg: TrainConfig, step: int, history: list[dict],
                    extra: dict | None = None) -> str:
    """Write a checkpoint and return the SHA-256 of the weight payload."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": CHECKPOINT_SCHEMA,
        "config": asdict(cfg),
        "step": step,
        "params": {k: p.data for k, p in model.params.items()},
    }
    weights = json.dumps(payload, separators=(",", ":"))
    digest = hashlib.sha256(weights.encode()).hexdigest()
    body = {
        "schema": CHECKPOINT_SCHEMA,
        "config": asdict(cfg),
        "step": step,
        "history": history,
        "optimizer": opt.state_dict(),
        "weights_sha256": digest,
        "params": payload["params"],
        "extra": extra or {},
    }
    path.write_text(json.dumps(body), encoding="utf-8")
    return digest


def load_checkpoint(path: str | Path, verify: bool = True):
    """Restore ``(model, optimizer, cfg, step, history, meta)``.

    Verifies the weight payload hash so a truncated or edited file is rejected
    rather than used to produce meaningless numbers.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema") != CHECKPOINT_SCHEMA:
        raise ValueError(f"unknown checkpoint schema {raw.get('schema')!r}")
    cfg = TrainConfig(**raw["config"])
    if verify:
        payload = json.dumps(
            {"schema": CHECKPOINT_SCHEMA, "config": raw["config"],
             "step": raw["step"], "params": raw["params"]},
            separators=(",", ":"))
        digest = hashlib.sha256(payload.encode()).hexdigest()
        if digest != raw.get("weights_sha256"):
            raise ValueError(
                f"checkpoint weight hash mismatch: file says "
                f"{raw.get('weights_sha256', '')[:16]}, computed {digest[:16]}")
    model = NativeModel(vocab_size=cfg.vocab_size, d_model=cfg.d_model,
                        n_layer=cfg.n_layer, ctx=cfg.ctx, seed=cfg.seed)
    for name, data in raw["params"].items():
        model.params[name].data = data
        model.params[name].grad = _zeros_like(data)
    opt = SGD(model, lr=cfg.lr, momentum=cfg.momentum,
              nesterov=cfg.nesterov, weight_decay=cfg.weight_decay)
    opt.load_state_dict(raw["optimizer"])
    meta = {"weights_sha256": raw.get("weights_sha256"),
            "extra": raw.get("extra", {})}
    return model, opt, cfg, raw["step"], raw["history"], meta


# ---------------------------------------------------------------------- train
def train(model: NativeModel, ids: list[int], cfg: TrainConfig,
          val_ids: list[int] | None = None,
          start_step: int = 0, history: list[dict] | None = None,
          opt: SGD | None = None, log=print) -> dict:
    """Run ``cfg.steps`` updates. Returns a result dict including history."""
    history = list(history or [])
    opt = opt or SGD(model, lr=cfg.lr, momentum=cfg.momentum,
                     nesterov=cfg.nesterov, weight_decay=cfg.weight_decay)
    t0 = time.perf_counter()
    batches = make_batches(ids, cfg.ctx, cfg.batch_size, cfg.seed, cfg.steps,
                           start_step)
    loss_window: list[float] = []
    for i in range(cfg.steps):
        step = start_step + i
        opt.lr = lr_at(step, cfg.lr, cfg.warmup,
                       start_step + cfg.steps, cfg.schedule, cfg.min_lr_ratio)
        toks, tgts = next(batches)
        for p in model.params.values():
            p.zero_grad()
        total = 0.0
        for x, y in zip(toks, tgts):
            loss, _l, cache = model.forward(x, y)
            model.backward(cache, scale=1.0 / len(toks))
            total += loss / len(toks)
        grad_norm = opt.step(clip=cfg.clip)
        loss_window.append(total)
        if not all(math.isfinite(v) for v in loss_window[-1:]):
            raise FloatingPointError(f"non-finite loss at step {step}")

        record = {"step": step, "loss": total, "grad_norm": grad_norm,
                  "lr": opt.lr}
        if val_ids is not None and (step + 1) % cfg.eval_every == 0:
            ev = evaluate(model, val_ids, cfg.ctx, cfg.eval_batches,
                          cfg.batch_size, seed=cfg.seed)
            record["val_loss"] = ev["loss"]
            record["val_bits_per_token"] = ev["bits_per_token"]
            log(f"  step {step + 1:5d}  train {total:.4f}  "
                f"val {ev['loss']:.4f}  gnorm {grad_norm:7.3f}  "
                f"lr {opt.lr:.5f}  {time.perf_counter() - t0:6.1f}s")
        elif (step + 1) % max(1, cfg.eval_every // 5) == 0:
            log(f"  step {step + 1:5d}  train {total:.4f}  "
                f"gnorm {grad_norm:7.3f}  lr {opt.lr:.5f}  "
                f"{time.perf_counter() - t0:6.1f}s")
        history.append(record)

    return {
        "history": history,
        "steps": start_step + cfg.steps,
        "duration_s": time.perf_counter() - t0,
        "final_loss": history[-1]["loss"] if history else None,
    }


def _zeros_like(data):
    if data and isinstance(data[0], list):
        return [[0.0] * len(row) for row in data]
    return [0.0] * len(data)
