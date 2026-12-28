"""M25: episode-level trainer for the native kernel.

Why this exists
---------------
`train_kernel.train()` streams fixed-length windows from a flat token stream and never passes
`loss_weights`, so the M24 mask had never been exercised in the production pathway — only in
reference scripts. The brief requires mask semantics to be verified "in the actual production
training pathway, not only in a reference implementation", and a retrieval task is a stream of
*variable-content episodes*, not a window of a corpus.

This module is therefore an episode stream over the same kernel, and it deliberately does NOT
reimplement the optimiser: it imports `lr_at` and `TrainConfig` from the production module and
follows `train()`'s update rule line for line (momentum, optional Nesterov, weight decay,
global-norm clipping, per-sequence forward/backward interleaving so the kernel cache stays
live). Anything that would make a run incomparable with production training has to be an
explicit, recorded choice.

One thing is deliberately different from `train()` and is worth stating: batches here are built
by sampling episodes, not by windowing a token stream, because an episode is the unit of the
task. Batch size, and therefore the effective gradient averaging, is unchanged.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from skyla.native.kernel import NativeKernel
from skyla.native.train import TrainConfig, lr_at


@dataclass
class EpisodeRun:
    steps: int
    lr: float = 0.05
    batch: int = 32
    warmup: int = 0
    schedule: str = "constant"
    min_lr_ratio: float = 0.0
    momentum: float = 0.9
    nesterov: bool = False
    weight_decay: float = 0.0
    clip: float | None = 1.0
    seed: int = 1
    mask: str = "answer"          # "answer" | "all"
    eval_every: int = 0           # 0 = do not evaluate during training


def loss_weights(length: int, mask: str) -> list[float] | None:
    """The objective. `answer` supervises only the final position; `all` is the plain mean.

    Normalisation is by the sum of weights, so `answer` concentrates the same total loss on
    one position. That also multiplies the effective step at that position by `length`, which
    is why every comparison in M25 pairs this with a step-count control.
    """
    if mask == "all":
        return None
    if mask == "answer":
        return [0.0] * (length - 1) + [1.0]
    raise ValueError(f"unknown mask {mask!r}")


def correct_prob(k: NativeKernel, ep) -> float:
    """Probability assigned to the correct answer at the answer position."""
    logits = k.forward(ep.seq, targets=None, want_logits=True)[-1]
    m = max(logits)
    e = [math.exp(v - m) for v in logits]
    return e[ep.target] / sum(e)


def accuracy(k: NativeKernel, eps) -> float:
    ok = 0
    for ep in eps:
        logits = k.forward(ep.seq, targets=None, want_logits=True)[-1]
        ok += max(range(len(logits)), key=lambda j: logits[j]) == ep.target
    return ok / len(eps)


def train_episodes(k: NativeKernel, train_eps, spec: EpisodeRun, val_eps=None,
                   on_step=None) -> dict:
    """Run `spec.steps` optimiser steps over a stream of episodes."""
    n = k.n_params
    m = [0.0] * n
    cfg = TrainConfig(lr=0.0, batch_size=spec.batch, steps=spec.steps, seed=spec.seed,
                      warmup=spec.warmup, clip=spec.clip, schedule=spec.schedule,
                      min_lr_ratio=spec.min_lr_ratio)
    rng = random.Random(spec.seed ^ 0x5EED)
    per_len = {}

    t0 = time.perf_counter()
    history = []
    for step in range(1, spec.steps + 1):
        batch = [train_eps[rng.randrange(len(train_eps))] for _ in range(spec.batch)]
        k.zero_grad()
        loss_sum = 0.0
        for ep in batch:
            T = len(ep.seq)
            w = per_len.setdefault((T, spec.mask), loss_weights(T, spec.mask))
            targets = ep.seq[1:] + [ep.target]
            if w is None:
                loss_sum += k.forward(ep.seq, targets=targets, want_logits=False)
                k.backward(ep.seq, targets, scale=1.0 / spec.batch)
            else:
                loss_sum += k.forward(ep.seq, targets=targets, want_logits=False,
                                      loss_weights=w)
                k.backward(ep.seq, targets, scale=1.0 / spec.batch, loss_weights=w)

        gnorm = math.sqrt(sum(g * g for g in k.grad))
        gscale = 1.0
        if spec.clip is not None and gnorm > spec.clip:
            gscale = spec.clip / gnorm
        lr = lr_at(step, spec.lr, spec.warmup, spec.steps, cfg.schedule, cfg.min_lr_ratio)

        # Per-group gradient norms are needed by Phase C. They are computed from the same
        # clipped gradient the optimiser actually uses, so they describe the update and not
        # a different quantity.
        groups = group_grad_norms(k, gscale)

        mu = spec.momentum
        for i in range(n):
            g = k.grad[i] * gscale
            if spec.weight_decay:
                g += spec.weight_decay * k.params[i]
            if mu > 0.0:
                mm = mu * m[i] + g
                m[i] = mm
                upd = g + mu * mm if spec.nesterov else mm
            else:
                upd = g
            k.params[i] -= lr * upd

        row = {"step": step, "train_loss": loss_sum / spec.batch, "grad_norm": gnorm,
               "lr": lr, **groups}
        # The step record is always kept: gradient norms and the loss curve are part of the
        # run record, not a debugging extra. Validation is the part that is conditional,
        # because it is the expensive part.
        if val_eps is not None and spec.eval_every and (
                step % spec.eval_every == 0 or step == spec.steps):
            row["val_acc"] = accuracy(k, val_eps)
            row["val_prob"] = sum(correct_prob(k, e) for e in val_eps) / len(val_eps)
            row["val_loss"] = sum(
                -math.log(max(correct_prob(k, e), 1e-12)) for e in val_eps) / len(val_eps)
        if step == 1 or step == spec.steps or (
                spec.eval_every and step % spec.eval_every == 0):
            history.append(row)
            if on_step is not None:
                on_step(step, k, row)
    return {"history": history, "seconds": time.perf_counter() - t0,
            "steps": spec.steps, "config": spec}


def _slice_norm(grad, off, n, scale):
    s = 0.0
    for i in range(off, off + n):
        g = grad[i] * scale
        s += g * g
    return math.sqrt(s)


def group_grad_norms(k: NativeKernel, gscale: float = 1.0) -> dict:
    """Gradient norm for each functional group, split Q/K/V inside Wqkv.

    Q, K and V share one matrix in this architecture, so a single `Wqkv` norm cannot tell you
    whether the query projection is learning. Wqkv is (3d, d) row-major, so rows 0..d-1 are
    Q, d..2d-1 are K and 2d..3d-1 are V.
    """
    d = k.d
    out = {}
    emb_off, emb_shape = k.block("tok_emb")
    out["emb"] = _slice_norm(k.grad, emb_off, emb_shape[0] * emb_shape[1], gscale)
    head_off, head_shape = k.block("Whead")
    out["head"] = _slice_norm(k.grad, head_off, head_shape[0] * head_shape[1], gscale)
    for l in range(k.L):
        off, shape = k.block(f"l{l}.Wqkv")
        for j, name in enumerate(("Q", "K", "V")):
            out[f"l{l}.{name}"] = _slice_norm(k.grad, off + j * d * d, d * d, gscale)
        off, shape = k.block(f"l{l}.Wout")
        out[f"l{l}.out"] = _slice_norm(k.grad, off, shape[0] * shape[1], gscale)
    return out
