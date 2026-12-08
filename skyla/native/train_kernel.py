"""M15 training driver over the C kernel.

Same optimiser mathematics as `skyla/native/train.py` — SGD with momentum, linear
warmup then cosine decay, global-norm clipping — but arranged for the kernel:
gradients are accumulated over a batch and then scaled by 1/batch_size before a
single step, which is how the Python `train()` already behaves and is not a change
in method.

Why this file and not `train.py`
--------------------------------
`train.py` drives one `NativeModel` instance per step with Python lists. Driving
the kernel needs a different inner loop, but the *config* and the *optimiser
update rule* are shared: the caller passes the same `TrainConfig`, and `lr_at` is
imported rather than reimplemented. Anything that would make M15 results
incomparable with M14 has to be an explicit, recorded choice here, not a silent
difference in the optimiser.

Records produced per run
------------------------
A JSON log with, per checkpoint interval: step, tokens processed, train loss,
validation loss, gradient norm (pre-clip), update-to-weight ratio, learning rate,
elapsed seconds, throughput, peak RSS. These are the quantities §6 of the brief
asks for, and they are written as training proceeds so a crashed run still yields
evidence.
"""
from __future__ import annotations

import json
import math
import random
import resource
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from skyla.native.kernel import NativeKernel
from skyla.native.train import TrainConfig, lr_at


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def init_kernel_weights(k: NativeKernel, seed: int, res_scale: float | None = None) -> None:
    """Initialise exactly as the Python reference does.

    Matching the reference's initialisation is not cosmetic: the residual-branch
    matrices are scaled by 1/sqrt(2L) so the residual stream does not grow with
    depth, and a model initialised differently is a different experiment. The
    distributions below are copied from `NativeModel._init_params`.
    """
    rng = random.Random(seed)
    d, L = k.d, k.L
    sigma = 0.02
    rs = 1.0 / math.sqrt(2.0 * L) if res_scale is None else res_scale

    def gauss(rows, cols, scale):
        return [rng.gauss(0.0, scale) for _ in range(rows * cols)]

    k.set("tok_emb", gauss(k.V, d, sigma))
    # M24: positional scheme changes which positional parameters exist at all. Absolute
    # (the default) keeps the pre-M24 layout exactly; the others add or omit tensors, so
    # this must branch rather than assume a pos_emb is always present.
    names = {n for n, _o, _s in k.spec}
    if "pos_emb" in names:
        k.set("pos_emb", gauss(k.T, d, sigma))
    if "rel_bias" in names:
        k.set("rel_bias", [0.0] * (2 * k.T - 1))
    for l in range(L):
        p = f"l{l}."
        k.set(p + "ln1_g", [1.0] * d)
        k.set(p + "ln1_b", [0.0] * d)
        k.set(p + "Wqkv", gauss(3 * d, d, sigma))
        k.set(p + "bqkv", [0.0] * (3 * d))
        k.set(p + "Wout", gauss(d, d, sigma * rs))
        k.set(p + "bout", [0.0] * d)
        k.set(p + "ln2_g", [1.0] * d)
        k.set(p + "ln2_b", [0.0] * d)
        k.set(p + "W1", gauss(4 * d, d, sigma))
        k.set(p + "b1", [0.0] * (4 * d))
        k.set(p + "W2", gauss(d, 4 * d, sigma * rs))
        k.set(p + "b2", [0.0] * d)
    k.set("lnf_g", [1.0] * d)
    k.set("lnf_b", [0.0] * d)
    k.set("Whead", gauss(k.V, d, sigma))
    k.set("bhead", [0.0] * k.V)


@dataclass
class RunSpec:
    """Everything needed to reproduce one training run."""
    model_id: str
    seed: int
    steps: int
    batch_size: int
    ctx: int
    lr: float
    warmup: int
    schedule: str = "cosine"
    min_lr_ratio: float = 0.1
    momentum: float = 0.9
    nesterov: bool = False
    weight_decay: float = 0.0
    clip: float | None = 1.0
    eval_every: int = 50
    eval_batches: int = 10
    dataset: str = ""
    split_fingerprint: str = ""
    tokenizer_fingerprint: str = ""
    notes: str = ""

    def to_config(self) -> TrainConfig:
        return TrainConfig(
            vocab_size=512, d_model=0, n_layer=0, ctx=self.ctx, seed=self.seed,
            batch_size=self.batch_size, steps=self.steps, lr=self.lr,
            warmup=self.warmup, schedule=self.schedule,
            min_lr_ratio=self.min_lr_ratio, momentum=self.momentum,
            nesterov=self.nesterov, weight_decay=self.weight_decay,
            clip=self.clip, eval_every=self.eval_every,
            eval_batches=self.eval_batches)


def make_batches(ids: list[int], ctx: int, batch_size: int, seed: int):
    """Infinite deterministic stream of (input, target) batches.

    Windows are drawn without replacement within an epoch and reshuffled when
    exhausted, so exposure is even; a position near the end of one epoch is not
    favoured over any other. This differs from M14's `make_batches` only in that
    it never ends, which lets a run specify tokens rather than epochs.
    """
    rng = random.Random(seed)
    n_windows = max(1, (len(ids) - 1) // ctx)
    while True:
        order = list(range(n_windows))
        rng.shuffle(order)
        # M22: iterate over the WHOLE shuffled order. The previous form,
        # `range(0, n_windows - batch_size + 1, batch_size)`, stops before the final
        # batch, so windows in the tail of every epoch were never drawn: measured at
        # n=16,752, batch=8 that is 8 windows (0.05% of the corpus, 1,024 tokens), and
        # window 16,751 was reached by no epoch of any run.
        #
        # Scale of the defect, stated honestly: 0.05% of tokens. It is not the cause of
        # the incoherent generation -- it is a correctness bug that had to be fixed
        # before an evaluation could be trusted, not a performance finding.
        for b in range(0, n_windows, batch_size):
            batch = []
            for w in order[b:b + batch_size]:
                s = w * ctx
                batch.append((ids[s:s + ctx], ids[s + 1:s + ctx + 1]))
            if batch:                      # keep the remainder batch rather than drop it
                yield batch


def evaluate_documents(k: NativeKernel, doc_ids: list[list[int]], ctx: int,
                       max_windows: int = 400) -> float:
    """Exact per-document bits/token, scored independently of the training batching.

    M22 added this because the held-out number had always been produced by the same
    windowing code path that feeds training. A defect in `make_batches` would then be
    invisible in *both* places: the loss curve and the held-out figure would agree with
    each other and both be wrong. This function takes whole documents, slides its own
    windows, and shares no code with `make_batches`.

    Documents are NOT concatenated: each is scored on its own, so no window spans two
    documents and no target can come from a neighbouring document.
    """
    tot_nats, n = 0.0, 0
    for ids in doc_ids:
        for st in range(0, len(ids) - 1, ctx):
            w = ids[st:st + ctx + 1]
            if len(w) < 2:
                break
            tot_nats += k.forward(w[:-1], targets=w[1:], want_logits=False) * (len(w) - 1)
            n += len(w) - 1
            if n >= max_windows * ctx:
                break
        if n >= max_windows * ctx:
            break
    return tot_nats / n if n else float("nan")


def evaluate(k: NativeKernel, ids: list[int], ctx: int, n_batches: int,
             seed: int = 12345) -> float:
    """Mean per-token loss over n_batches held-out windows.

    Uses a fixed seed so the validation sample is identical for every checkpoint
    of a run and comparable across runs. A shifting validation set would make a
    loss curve partly a record of which windows happened to be drawn.
    """
    rng = random.Random(seed)
    n_windows = max(1, (len(ids) - 1) // ctx)
    starts = rng.sample(range(n_windows), min(n_batches, n_windows))
    total = 0.0
    for s in starts:
        i = s * ctx
        total += k.eval_loss(ids[i:i + ctx], ids[i + 1:i + ctx + 1])
    return total / len(starts)


def train(k: NativeKernel, train_ids: list[int], val_ids: list[int],
          spec: RunSpec, log_path: Path | None = None,
          should_stop=None, on_step=None) -> dict:
    """Run `spec.steps` optimiser steps. Returns the run record.

    `should_stop` is an optional callable consulted every step so a long run can
    be interrupted without losing the log; interrupting is recorded as such.

    `on_step(step, kernel, row)` is called after each parameter update, where `row`
    is the evaluation record for that step (only populated when the step is an
    evaluation step, otherwise the last row seen). M19 uses it to snapshot weights at
    predeclared steps *inside* one uninterrupted run. That matters: a checkpoint taken
    by restarting training for a shorter horizon is only equivalent if the data order
    and the learning-rate schedule both ignore the horizon. Data order does, but a
    cosine schedule does not - it decays over `spec.steps` - so restarting would produce
    a different trajectory and the checkpoints would not be prefixes of one another.
    Snapshotting in-loop makes prefix-equivalence true by construction.
    """
    n = k.n_params
    m = [0.0] * n          # momentum buffer
    cfg = spec.to_config()
    rng = random.Random(spec.seed ^ 0x5EED)
    batches = make_batches(train_ids, spec.ctx, spec.batch_size, spec.seed)

    history = []
    t_start = time.perf_counter()
    stopped_early = False
    tokens_seen = 0

    for step in range(1, spec.steps + 1):
        if should_stop is not None and step % 20 == 0 and should_stop():
            stopped_early = True
            break

        batch = next(batches)
        k.zero_grad()
        loss_sum = 0.0
        # Forward and backward are interleaved per sequence, not batched into two
        # loops. The kernel backpropagates through the activations of the most
        # recent forward, so a forward-then-backward split across the whole batch
        # would either need every sequence's activations resident at once (T*d
        # per layer per item, which does not fit at batch 32) or would silently
        # reuse the wrong cache. Interleaving keeps one sequence's cache live.
        for inp, tgt in batch:
            loss_sum += k.forward(inp, targets=tgt, want_logits=False)
            # `scale` multiplies dlogits and the kernel divides by T, so
            # 1/batch_size averages the batch's gradient.
            k.backward(inp, tgt, scale=1.0 / spec.batch_size)
        tokens_seen += spec.batch_size * spec.ctx
        train_loss = loss_sum / spec.batch_size

        # Gradient norm and update-to-weight ratio, both pre-clip.
        gnorm = 0.0
        for i in range(n):
            g = k.grad[i]
            gnorm += g * g
        gnorm = math.sqrt(gnorm)
        clip = spec.clip
        gscale = 1.0
        if clip is not None and gnorm > clip:
            gscale = clip / gnorm

        lr = lr_at(step, spec.lr, spec.warmup, spec.steps, cfg.schedule,
                   cfg.min_lr_ratio)
        upd_sq = 0.0
        w_sq = 0.0
        if spec.momentum > 0.0:
            mu = spec.momentum
            for i in range(n):
                g = k.grad[i] * gscale
                if spec.weight_decay:
                    g += spec.weight_decay * k.params[i]
                mm = mu * m[i] + g
                m[i] = mm
                upd = mm if not spec.nesterov else g + mu * mm
                d = -lr * upd
                k.params[i] += d
                upd_sq += d * d
                w_sq += k.params[i] * k.params[i]
        else:
            for i in range(n):
                g = k.grad[i] * gscale
                if spec.weight_decay:
                    g += spec.weight_decay * k.params[i]
                d = -lr * g
                k.params[i] += d
                upd_sq += d * d
                w_sq += k.params[i] * k.params[i]

        if step == 1 or step % spec.eval_every == 0 or step == spec.steps:
            val_loss = evaluate(k, val_ids, spec.ctx, spec.eval_batches)
            elapsed = time.perf_counter() - t_start
            rec = {
                "step": step,
                "tokens": tokens_seen,
                "epochs": tokens_seen / max(1, len(train_ids)),
                "train_loss": train_loss,
                "val_loss": val_loss,
                "grad_norm": gnorm,
                "update_to_weight": math.sqrt(upd_sq / w_sq) if w_sq else None,
                "lr": lr,
                "elapsed_s": elapsed,
                "tok_per_s": tokens_seen / elapsed if elapsed else None,
                "peak_rss_mb": peak_rss_mb(),
            }
            history.append(rec)
            if log_path is not None:
                _append_log(log_path, rec)

        if on_step is not None:
            on_step(step, k, history[-1] if history else None)

    total_s = time.perf_counter() - t_start
    return {
        "spec": asdict(spec),
        "params": n,
        "history": history,
        "tokens_processed": tokens_seen,
        "epochs": tokens_seen / max(1, len(train_ids)),
        "duration_s": total_s,
        "tok_per_s": tokens_seen / total_s if total_s else None,
        "peak_rss_mb": peak_rss_mb(),
        "stopped_early": stopped_early,
        "final_train_loss": history[-1]["train_loss"] if history else None,
        "final_val_loss": history[-1]["val_loss"] if history else None,
        "weights_sha256": k.weights_sha256(),
    }


def _append_log(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


def save_weights(path: Path, k: NativeKernel, extra: dict | None = None) -> dict:
    """Persist weights as float64 binary plus a JSON header.

    Binary rather than JSON because a 1M-parameter JSON checkpoint is ~20 MB of
    text that costs seconds to parse on every load. The header carries the shape,
    the weight hash and the run metadata, so a checkpoint is self-describing and
    a mismatched load is refused rather than silently reinterpreted.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    import struct
    # Refuse a path that would collide with the binary. A caller passing
    # ".../final.f64" made `with_suffix(".f64")` return that same path, so the
    # JSON header overwrote the weights immediately after they were written and
    # left a 784-byte file that still reported a valid hash. Twelve M16
    # checkpoints were destroyed this way. An explicit error is cheaper than a
    # silent one.
    if path.suffix == ".f64":
        raise ValueError(
            f"save_weights({path}): header path must not end in .f64; the binary "
            f"is written to the same path and would be overwritten. Pass the "
            f".json header path instead.")
    blob = path.with_suffix(".f64")
    with open(blob, "wb") as fh:
        fh.write(struct.pack(f"<{k.n_params}d", *k.params))
    header = {
        "format": "skyla-flat-f64-v1",
        "vocab_size": k.V, "d_model": k.d, "n_layer": k.L, "ctx": k.T,
        "n_params": k.n_params,
        "weights_sha256": k.weights_sha256(),
        "param_order": [name for name, _o, _s in k.spec],
        "weights_file": blob.name,
    }
    if extra:
        header.update(extra)
    path.write_text(json.dumps(header, indent=1) + "\n", encoding="utf-8")
    return header


def load_weights(path: Path) -> NativeKernel:
    import struct
    header = json.loads(Path(path).read_text(encoding="utf-8"))
    k = NativeKernel(header["vocab_size"], header["d_model"],
                     header["n_layer"], header["ctx"])
    blob = Path(path).with_suffix(".f64")
    raw = blob.read_bytes()
    n = header["n_params"]
    if len(raw) != n * 8:
        raise ValueError(f"{blob}: {len(raw)} bytes, expected {n * 8}")
    vals = struct.unpack(f"<{n}d", raw)
    for i, v in enumerate(vals):
        k.params[i] = v
    if k.weights_sha256() != header["weights_sha256"]:
        raise ValueError(f"{path}: weight hash mismatch after load")
    return k
