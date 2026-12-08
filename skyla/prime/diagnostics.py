"""Activation and gradient diagnostics for SKYLA Prime training.

Built for the question the screening run left open: the residual stream's RMS
grew by a factor of 17.96 over 60 steps. This module measures the quantities
needed to say whether that is an instability or a misleading ratio.

The key distinction it is designed to expose:

    growth factor = rms_final / rms_initial

is a ratio against the *initial* scale. If the initial residual RMS is very
small (0.028 here, from std=0.02 embeddings) and the trained RMS settles at a
perfectly ordinary 0.5, the ratio is 18x while nothing is diverging. A ratio
cannot distinguish "normalised upward to a healthy scale" from "running away",
because both look like a large factor.

So this module reports, for every layer and every checkpoint:

  absolute RMS at input, after attention, after MLP, and at the output
  the *write* magnitudes (attention and MLP contributions)
  whether the sequence is still growing at the last measurement
  the layer-norm output RMS, which should stay near a constant
  gradient norms before and after clipping
  update-to-parameter ratios

Only then is a growth factor interpretable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from skyla.prime.model import forward, matvec


# ---------------------------------------------------------------------------
# basic measures
# ---------------------------------------------------------------------------

def rms(rows: list[list[float]]) -> float:
    vals = [v for row in rows for v in row]
    if not vals:
        return 0.0
    return math.sqrt(sum(v * v for v in vals) / len(vals))


def max_abs(rows: list[list[float]]) -> float:
    vals = [abs(v) for row in rows for v in row]
    return max(vals) if vals else 0.0


def l2(rows: list[list[float]]) -> float:
    return math.sqrt(sum(v * v for row in rows for v in row))


def flat_norm(tensors) -> float:
    """L2 norm across a nested structure of floats, lists and dicts.

    Must accept a dict: gradient and parameter trees are dicts at the top level.
    An earlier version did `stack = list(tensors)`, which iterates a dict's
    *keys* -- strings -- so every gradient norm came back as exactly 0.0. That
    is a silent wrong answer, not an error, which is why every checkpoint in the
    first trace reported `gnorm 0.000` and `clipped False`.
    """
    total = 0.0
    if isinstance(tensors, dict):
        stack = list(tensors.values())
    elif isinstance(tensors, (list, tuple)):
        stack = list(tensors)
    elif isinstance(tensors, (int, float)):
        return abs(float(tensors))
    else:
        return 0.0
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, (list, tuple)):
            stack.extend(x)
        elif isinstance(x, (int, float)):
            total += x * x
    return math.sqrt(total)


# ---------------------------------------------------------------------------
# per-layer forward trace
# ---------------------------------------------------------------------------

@dataclass
class LayerTrace:
    index: int
    resid_in_rms: float
    resid_in_max: float
    ln1_out_rms: float
    att_out_rms: float        # raw attention output, before projection
    att_write_rms: float      # projected attention contribution
    resid_mid_rms: float      # after attention residual add
    ln2_out_rms: float
    mlp_hidden_rms: float      # post-activation hidden
    mlp_write_rms: float       # projected MLP contribution
    resid_out_rms: float
    att_write_share: float     # att_write / resid_mid
    mlp_write_share: float     # mlp_write / resid_out

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def trace_forward(cfg, params: dict, tokens: list[int]) -> dict:
    """Run one forward pass and measure magnitudes at every layer boundary.

    Complements from the existing cache rather than re-deriving the forward
    pass, so the numbers describe the same computation the model actually runs.
    The projections are recomputed with `matvec` on the cached activations,
    which is deterministic and matches `forward` exactly.
    """
    C = cfg.n_embd
    logits, cache = forward(cfg, params, tokens)

    tokens_in, x_in = cache.emb
    layers: list[LayerTrace] = []

    x = x_in
    for li, lc in enumerate(cache.layer):
        L = params["layers"][li]

        att_out = lc["att_out"]
        att_proj = [[a + L["bproj"][i] for i, a in enumerate(r)]
                    for r in [matvec(L["wproj"], row) for row in att_out]]
        x1 = [[x[t][i] + att_proj[t][i] for i in range(C)]
              for t in range(len(x))]

        act = lc["act"]
        out = [[a + L["bout"][i] for i, a in enumerate(r)]
               for r in [matvec(L["wout"], row) for row in act]]
        x_out = [[x1[t][i] + out[t][i] for i in range(C)]
                 for t in range(len(x1))]

        resid_mid = rms(x1)
        resid_out = rms(x_out)
        aw = rms(att_proj)
        mw = rms(out)

        layers.append(LayerTrace(
            index=li,
            resid_in_rms=rms(x),
            resid_in_max=max_abs(x),
            ln1_out_rms=rms(lc["xn"]),
            att_out_rms=rms(att_out),
            att_write_rms=aw,
            resid_mid_rms=resid_mid,
            ln2_out_rms=rms(lc["xn2"]),
            mlp_hidden_rms=rms(act),
            mlp_write_rms=mw,
            resid_out_rms=resid_out,
            att_write_share=(aw / resid_mid) if resid_mid else float("nan"),
            mlp_write_share=(mw / resid_out) if resid_out else float("nan"),
        ))
        x = x_out

    return {
        "n_tokens": len(tokens),
        "embed_rms": rms(x_in),
        "final_ln_rms": rms(cache.lnf[0]),
        "logit_rms": rms(logits),
        "logit_max": max_abs(logits),
        "resid_out_rms": rms(x),
        "growth_factor": (rms(x) / rms(x_in)) if rms(x_in) else float("nan"),
        "layers": layers,
    }


def summarize_trace(tr: dict) -> dict:
    """Flat summary suitable for a table row."""
    return {
        "embed_rms": tr["embed_rms"],
        "resid_out_rms": tr["resid_out_rms"],
        "growth_factor": tr["growth_factor"],
        "final_ln_rms": tr["final_ln_rms"],
        "logit_rms": tr["logit_rms"],
        "logit_max": tr["logit_max"],
    }


def per_layer_growth(tr: dict) -> list[float]:
    """Ratio of each layer's output residual RMS to its input residual RMS.

    A stable network has every value near 1.0: each block adds a contribution
    without dominating what is already there.
    """
    out = []
    for layer in tr["layers"]:
        a = layer.resid_in_rms
        b = layer.resid_out_rms
        out.append((b / a) if a else float("nan"))
    return out


# ---------------------------------------------------------------------------
# gradient trace
# ---------------------------------------------------------------------------

def grad_norm(grads: dict) -> float:
    """Global gradient L2 norm over every parameter tensor."""
    return flat_norm(list(grads.values()) if isinstance(grads, dict) else grads)


def clip_gradients(grads: dict, max_norm: float) -> tuple[dict, float, bool]:
    """Scale gradients to a global norm cap.

    Returns (scaled_grads, pre_clip_norm, applied). The pre-clip norm is
    returned so callers can record what clipping actually saw; a clip statistic
    without the norm it acted on cannot be interpreted.
    """
    total = grad_norm(grads)
    if total <= max_norm or total == 0.0:
        return grads, total, False
    scale = max_norm / total
    return _scale_tree(grads, scale), total, True


def _scale_tree(node, s: float):
    if isinstance(node, dict):
        return {k: _scale_tree(v, s) for k, v in node.items()}
    if isinstance(node, list):
        return [_scale_tree(v, s) for v in node]
    if isinstance(node, float):
        return node * s
    return node


def update_to_param_ratio(params: dict, updates: dict) -> dict:
    """Per-family update magnitude relative to the parameter magnitude.

    Family-level ratios matter because a single global number hides a small
    group being updated far more aggressively than the rest.
    """
    out = {}
    for family in params:
        p = params[family]
        u = updates.get(family)
        if u is None:
            continue
        pn = flat_norm(p) if not isinstance(p, list) or not p else _norm_any(p)
        un = _norm_any(u)
        out[family] = {
            "param_norm": pn,
            "update_norm": un,
            "ratio": (un / pn) if pn else float("nan"),
        }
    return out


def _norm_any(node) -> float:
    if isinstance(node, (int, float)):
        return abs(node)
    if isinstance(node, (list, tuple)):
        return math.sqrt(sum(_norm_any(v) ** 2 for v in node))
    if isinstance(node, dict):
        return math.sqrt(sum(_norm_any(v) ** 2 for v in node.values()))
    return 0.0


# ---------------------------------------------------------------------------
# stability verdict
# ---------------------------------------------------------------------------

def stability_verdicts(traces: list[dict], *, rel_tol: float = 1e-6) -> dict:
    """Decide whether a training trajectory shows instability.

    Deliberately distinguishes three different questions that a single "growth
    factor" conflates:

      plateau    is the final RMS still growing at the last measurement?
      bounded    is the absolute RMS plausible for the architecture?
      per-layer  does any single block amplify its input strongly?
    """
    if not traces:
        return {"status": "no data"}

    finals = [t["resid_out_rms"] for t in traces]
    growths = [t["growth_factor"] for t in traces]

    # still growing at the end?
    if len(finals) >= 3:
        d_last = finals[-1] - finals[-2]
        d_prev = finals[-2] - finals[-3]
        increasing = d_last > 0 and abs(d_last) >= abs(d_prev) * 0.5
        last_rel_change = (abs(d_last) / finals[-2]) if finals[-2] else 0.0
    else:
        increasing = None
        last_rel_change = float("nan")

    # per-layer amplification at the final measurement
    final_layers = per_layer_growth(traces[-1])
    worst_layer = max(final_layers) if final_layers else float("nan")

    bounded = finals[-1] < 100.0
    stable_per_layer = worst_layer < 4.0

    return {
        "n_checkpoints": len(traces),
        "final_resid_rms": finals[-1],
        "max_resid_rms": max(finals),
        "growth_factor_initial_to_final": growths[-1],
        "growth_factor_peak": max(growths),
        "last_relative_change": last_rel_change,
        "still_increasing": increasing,
        "worst_per_layer_amplification": worst_layer,
        "absolute_scale_bounded": bounded,
        "per_layer_stable": stable_per_layer,
        "verdict": _verdict(increasing, bounded, stable_per_layer),
        "note": (
            "A large initial-to-final growth factor is not by itself instability. "
            "It compares the trained scale against an arbitrary initial scale. "
            "The questions that decide stability are whether the absolute scale "
            "stays bounded, whether it is still growing at the end, and whether "
            "any single block amplifies its input."
        ),
    }


def _verdict(increasing, bounded, per_layer_stable) -> str:
    if not bounded:
        return "UNSTABLE: absolute residual scale is implausibly large"
    if per_layer_stable and increasing is False:
        return "STABLE: bounded, plateaued, no per-layer amplification"
    if per_layer_stable and increasing:
        return "SETTLING: bounded and per-layer stable, but still rising"
    if not per_layer_stable and increasing is False:
        return "SUSPECT: plateaued but a block amplifies its input"
    return "SUSPECT: still rising and a block amplifies its input"
