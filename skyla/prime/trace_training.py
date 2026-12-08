"""Traced training: measure magnitudes and gradients through the run.

The screening run reported residual growth of 17.96x after 60 steps and no
explanation. This module re-runs that trajectory while recording, at fixed
checkpoints, everything needed to diagnose it.

Checkpoints are the ones the brief names: init, step 1, 5, 10, 25, 60.

At each checkpoint it records:
  residual RMS at every layer boundary (input, after attention, after MLP)
  the attention and MLP *write* magnitudes, which are what inflate a residual
  layer-norm output RMS, which should stay near a constant
  gradient norm before clipping and the scale clipping applied
  update-to-parameter ratio per family
  the full forward trace for the last batch

It reuses `forward`, `backward`, `cross_entropy` and `AdamW` from the real
training code rather than reimplementing them, so the numbers describe the
model that actually trains. Where it steps the optimiser by hand it is because
the pre-clip gradient norm and the post-clip scale must both be captured, and
`AdamW.step` returns only the former.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from skyla.prime.diagnostics import (
    flat_norm,
    l2,
    max_abs,
    per_layer_growth,
    rms,
    summarize_trace,
    trace_forward,
    update_to_param_ratio,
)
from skyla.prime.model import cross_entropy, forward, backward
from skyla.prime.train import AdamW, batch_loss_and_grads, make_batches
import random


DEFAULT_CHECKPOINTS = (0, 1, 5, 10, 25, 60)


@dataclass
class CheckpointRecord:
    step: int
    train_loss: float | None
    val_loss: float | None
    lr: float
    grad_norm_pre_clip: float
    grad_norm_post_clip: float
    clip_scale: float
    clipped: bool
    embed_rms: float
    resid_out_rms: float
    growth_factor: float
    final_ln_rms: float
    logit_rms: float
    per_layer_growth: list[float]
    layer_detail: list[dict]
    update_ratios: dict
    param_norm: float
    weight_norm_by_family: dict

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _param_family_norms(params: dict) -> dict:
    out = {}
    for k, v in params.items():
        if k == "layers":
            for i, layer in enumerate(v):
                for name, tensor in layer.items():
                    out[f"layers.{i}.{name}"] = flat_norm(tensor)
        else:
            out[k] = flat_norm(v)
    return out


def _update_ratios(params: dict, before: dict) -> dict:
    """L2 size of the change each parameter family underwent."""
    out = {}
    for k in params:
        if k == "layers":
            for i, (a, b) in enumerate(zip(before["layers"], params["layers"])):
                for name in b:
                    diff = _diff_norm(a[name], b[name])
                    pn = flat_norm(b[name])
                    out[f"layers.{i}.{name}"] = (
                        diff / pn if pn else float("nan"))
        else:
            diff = _diff_norm(before[k], params[k])
            pn = flat_norm(params[k])
            out[k] = (diff / pn) if pn else float("nan")
    return out


def _diff_norm(a, b) -> float:
    if isinstance(a, (int, float)):
        return abs(b - a)
    if isinstance(a, list):
        return math.sqrt(sum(_diff_norm(x, y) ** 2 for x, y in zip(a, b)))
    if isinstance(a, dict):
        return math.sqrt(sum(_diff_norm(a[k], b[k]) ** 2 for k in a))
    return 0.0


def _deepcopy_params(p):
    if isinstance(p, list):
        return [_deepcopy_params(v) for v in p]
    if isinstance(p, dict):
        return {k: _deepcopy_params(v) for k, v in p.items()}
    return p


def trace_training(cfg, params: dict, train_ids: list[int], val_ids: list[int],
                   *, steps: int = 60, lr: float = 3e-3, warmup: int = 6,
                   batch_size: int = 2, grad_clip: float = 1.0,
                   weight_decay: float = 0.01, seed: int = 1337,
                   checkpoints=DEFAULT_CHECKPOINTS,
                   trace_tokens: int = 32,
                   max_val_windows: int = 16) -> dict:
    """Train for `steps`, recording a full diagnostic at each checkpoint.

    `trace_tokens` is the sequence length used for the forward trace. It is held
    fixed across checkpoints so the ratios are comparable.
    """
    from skyla.prime.train import evaluate

    opt = AdamW(lr=lr, weight_decay=weight_decay, grad_clip=grad_clip)
    rng = random.Random(seed)
    snapshots: list[CheckpointRecord] = []
    cpset = set(checkpoints)
    trace_seq = train_ids[:trace_tokens]
    if len(trace_seq) < 2:
        trace_seq = list(range(1, trace_tokens + 1))

    val_targets = val_ids[1:] if val_ids else []
    history: list[dict] = []

    def record(step: int, train_loss, lr_now, gn, post_gn, scale, clipped,
               before_params) -> CheckpointRecord:
        tr = trace_forward(cfg, params, trace_seq)
        s = summarize_trace(tr)
        layer_detail = [
            {"layer": L.index, "resid_in": L.resid_in_rms,
             "att_write": L.att_write_rms, "att_share": L.att_write_share,
             "resid_mid": L.resid_mid_rms, "mlp_write": L.mlp_write_rms,
             "mlp_share": L.mlp_write_share, "resid_out": L.resid_out_rms,
             "ln1_out": L.ln1_out_rms, "ln2_out": L.ln2_out_rms}
            for L in tr["layers"]
        ]
        val_loss = None
        if val_ids:
            ev = evaluate(cfg, params, val_ids, val_targets,
                          max_windows=max_val_windows)
            val_loss = ev["loss_nats_per_token"]
        return CheckpointRecord(
            step=step, train_loss=train_loss, val_loss=val_loss, lr=lr_now,
            grad_norm_pre_clip=gn, grad_norm_post_clip=post_gn,
            clip_scale=scale, clipped=clipped,
            embed_rms=s["embed_rms"], resid_out_rms=s["resid_out_rms"],
            growth_factor=s["growth_factor"], final_ln_rms=s["final_ln_rms"],
            logit_rms=s["logit_rms"],
            per_layer_growth=per_layer_growth(tr),
            layer_detail=layer_detail,
            update_ratios=(_update_ratios(before_params, params)
                           if before_params is not None else {}),
            param_norm=sum(v * v for v in _param_family_norms(params).values()) ** 0.5,
            weight_norm_by_family=_param_family_norms(params),
        )

    if 0 in cpset:
        snapshots.append(record(0, None, 0.0, 0.0, 0.0, 1.0, False, None))

    for step in range(1, steps + 1):
        if step <= warmup:
            lr_now = lr * step / max(1, warmup)
        else:
            # Denominated by steps + 1 so the final step is not a zero-length
            # update; see the note in skyla/prime/train.py.
            frac = (step - warmup) / max(1, steps + 1 - warmup)
            lr_now = lr * 0.5 * (1.0 + math.cos(math.pi * min(1.0, frac)))
        opt.lr = lr_now

        batch = make_batches(train_ids, cfg.block_size, batch_size, rng, 1)[0]
        loss, grads = batch_loss_and_grads(cfg, params, batch)

        # capture pre-clip norm, then apply the optimiser exactly as AdamW does
        before_params = _deepcopy_params(params) if step in cpset else None
        pre_norm = flat_norm(grads)
        scale = 1.0
        if grad_clip > 0 and pre_norm > grad_clip:
            scale = grad_clip / pre_norm
        post_norm = pre_norm * scale
        opt.step(params, grads)
        history.append({"step": step, "train_loss": loss, "lr": lr_now,
                        "grad_norm": pre_norm})

        if step in cpset:
            snapshots.append(record(step, loss, lr_now, pre_norm, post_norm,
                                    scale, scale < 1.0, before_params))

    return {
        "steps": steps,
        "config": cfg.as_dict(),
        "hyperparameters": {"lr": lr, "warmup": warmup, "batch_size": batch_size,
                            "grad_clip": grad_clip,
                            "weight_decay": weight_decay, "seed": seed},
        "checkpoints": [s.as_dict() for s in snapshots],
        "history": history,
        "clip_events": opt.clip_events,
        "final_fingerprint": __import__("skyla.prime.model", fromlist=["x"])
        .params_fingerprint(cfg, params, seed),
    }
