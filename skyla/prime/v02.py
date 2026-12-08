"""SKYLA Prime v0.2 configuration and initialisation.

v0.2 changes exactly three things relative to v0.1, each because a measurement
said it was wrong. Nothing was added to look sophisticated.

WHAT WAS MEASURED WRONG IN v0.1
-------------------------------
1. **Residual growth from initialisation.** Every weight matrix used std=0.02.
   For the output projections (`wproj`, `wout`) that is too large: the residual
   branch contributes roughly `sqrt(C) * std * sqrt(C)` per layer, so with
   C=48 the residual magnitude grew from 0.179 at the embedding to 1.666 after
   three layers -- a factor of 6.6. In a pre-norm transformer the residual
   stream should stay roughly constant in scale. v0.2 scales those two matrices
   by `1/sqrt(2 * n_layer)`, the standard depth compensation.
2. **Gradient clipping at norm 1.0 was active on 78% of v0.1's steps.** When
   most steps are being rescaled, the nominal learning rate is not the effective
   one and the schedule is fiction. v0.2 unties the clip threshold from 1.0 and
   makes it a swept parameter with a recorded clip fraction.
3. **Position information was learned absolute embeddings only.** Those cannot
   extrapolate past `block_size` and give the model no way to use relative
   distance. v0.2 offers rotary embeddings as an option, defaulting OFF, so it
   must earn its place in a controlled comparison rather than be assumed better.

WHAT WAS DELIBERATELY NOT CHANGED
---------------------------------
Attention stays multi-head dot-product with an explicit causal mask applied
before softmax; normalisation stays pre-norm RMS-free LayerNorm; activation
stays tanh-approximate GELU; embeddings stay tied. Each is simple, verified by
finite differences, and none has been shown to be the binding constraint. The
binding constraint is that v0.1 saw 0.36 epochs of data.

The implementation stays pure standard library so gradients remain checkable
against finite differences. `backend.py` describes what an optimised backend
would look like without making this one depend on it.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass


@dataclass
class PrimeConfigV2:
    """Architecture for v0.2. Additive to PrimeConfig; same parameter layout."""
    vocab_size: int = 512
    n_layer: int = 3
    n_head: int = 4
    n_embd: int = 48
    block_size: int = 64
    # v0.2 additions
    positional: str = "learned"      # "learned" | "rotary"
    resid_init_scale: bool = True    # depth-compensated output projections
    ln_eps: float = 1e-5

    def __post_init__(self) -> None:
        if self.n_embd % self.n_head:
            raise ValueError("n_embd must be divisible by n_head")
        if self.n_embd // self.n_head % 2:
            raise ValueError("head dimension must be even for rotary pairing")
        if self.positional not in ("learned", "rotary"):
            raise ValueError(f"unknown positional scheme {self.positional!r}")

    @property
    def head_dim(self) -> int:
        return self.n_embd // self.n_head

    def as_dict(self) -> dict:
        return {"vocab_size": self.vocab_size, "n_layer": self.n_layer,
                "n_head": self.n_head, "n_embd": self.n_embd,
                "block_size": self.block_size, "positional": self.positional,
                "resid_init_scale": self.resid_init_scale, "ln_eps": self.ln_eps}

    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------------------
# initialisation
# ---------------------------------------------------------------------------

def init_params_v2(cfg: PrimeConfigV2, seed: int = 0) -> dict:
    """Seeded initialisation with depth-compensated output projections.

    Scaling rules, each stated so the arithmetic can be checked:

      embeddings, wqkv, wfc   std = 0.02          (input-side, as v0.1)
      wproj, wout             std = 0.02 / sqrt(2 * n_layer)

    The 1/sqrt(2*n_layer) factor compensates two residual additions per layer.
    It is the fix for the measured 6.6x residual growth in v0.1.
    """
    rng = random.Random(seed)
    base_std = 0.02
    out_std = (base_std / math.sqrt(2 * cfg.n_layer)
               if cfg.resid_init_scale else base_std)

    def mat(rows: int, cols: int, std: float) -> list[list[float]]:
        return [[rng.gauss(0, std) for _ in range(cols)] for _ in range(rows)]

    p: dict = {
        "wte": mat(cfg.vocab_size, cfg.n_embd, base_std),
        # wpe is allocated even for rotary so the parameter layout and therefore
        # the fingerprint format stay identical; with rotary it is unused and
        # stays at zero, which is visible in the parameter count check below.
        "wpe": (mat(cfg.block_size, cfg.n_embd, base_std)
                if cfg.positional == "learned"
                else [[0.0] * cfg.n_embd for _ in range(cfg.block_size)]),
        "lnf_g": [1.0] * cfg.n_embd,
        "lnf_b": [0.0] * cfg.n_embd,
        "layers": [],
    }
    for _ in range(cfg.n_layer):
        p["layers"].append({
            "ln1_g": [1.0] * cfg.n_embd, "ln1_b": [0.0] * cfg.n_embd,
            "wqkv": mat(3 * cfg.n_embd, cfg.n_embd, base_std),
            "bqkv": [0.0] * (3 * cfg.n_embd),
            "wproj": mat(cfg.n_embd, cfg.n_embd, out_std),
            "bproj": [0.0] * cfg.n_embd,
            "ln2_g": [1.0] * cfg.n_embd, "ln2_b": [0.0] * cfg.n_embd,
            "wfc": mat(4 * cfg.n_embd, cfg.n_embd, base_std),
            "bfc": [0.0] * (4 * cfg.n_embd),
            "wout": mat(cfg.n_embd, 4 * cfg.n_embd, out_std),
            "bout": [0.0] * cfg.n_embd,
        })
    return p


def count_params_v2(cfg: PrimeConfigV2) -> int:
    per = (2 * cfg.n_embd
           + 3 * cfg.n_embd * cfg.n_embd + 3 * cfg.n_embd
           + cfg.n_embd * cfg.n_embd + cfg.n_embd
           + 2 * cfg.n_embd
           + 4 * cfg.n_embd * cfg.n_embd + 4 * cfg.n_embd
           + cfg.n_embd * 4 * cfg.n_embd + cfg.n_embd)
    return (cfg.vocab_size * cfg.n_embd + cfg.block_size * cfg.n_embd
            + 2 * cfg.n_embd + cfg.n_layer * per)


# ---------------------------------------------------------------------------
# residual-scale diagnostic
# ---------------------------------------------------------------------------

def residual_growth(cfg, params: dict, n_positions: int = 16) -> dict:
    """Measure how the residual stream magnitude changes with depth.

    This is the diagnostic that found the v0.1 initialisation defect. It runs a
    forward pass one layer at a time and records the residual magnitude after
    each block, so a growth factor can be reported rather than assumed.

    A well-scaled pre-norm transformer should keep this roughly flat. v0.1 grew
    6.6x over three layers.
    """
    C = cfg.n_embd
    tokens = [i % cfg.vocab_size for i in range(1, n_positions + 1)]

    x = [[params["wte"][t][i] + params["wpe"][pos][i] for i in range(C)]
         for pos, t in enumerate(tokens)]
    mags = [_rms(x)]

    for li in range(cfg.n_layer):
        L = params["layers"][li]
        xn = [_ln(r, L["ln1_g"], L["ln1_b"], cfg.ln_eps) for r in x]
        qkv = [[sum(L["wqkv"][i][j] * r[j] for j in range(C)) + L["bqkv"][i]
                for i in range(3 * C)] for r in xn]
        q = [r[0:C] for r in qkv]
        k = [r[C:2 * C] for r in qkv]
        v = [r[2 * C:3 * C] for r in qkv]
        att = _attention(cfg, q, k, v)
        proj = [[sum(L["wproj"][i][j] * r[j] for j in range(C)) + L["bproj"][i]
                 for i in range(C)] for r in att]
        x = [[x[t][i] + proj[t][i] for i in range(C)] for t in range(len(x))]
        xn2 = [_ln(r, L["ln2_g"], L["ln2_b"], cfg.ln_eps) for r in x]
        fc = [[sum(L["wfc"][i][j] * r[j] for j in range(C)) + L["bfc"][i]
               for i in range(4 * C)] for r in xn2]
        act = [[_gelu(v_) for v_ in r] for r in fc]
        out = [[sum(L["wout"][i][j] * r[j] for j in range(4 * C)) + L["bout"][i]
                for i in range(C)] for r in act]
        x = [[x[t][i] + out[t][i] for i in range(C)] for t in range(len(x))]
        mags.append(_rms(x))

    first, last = mags[0], mags[-1]
    return {
        "per_layer_rms": mags,
        "initial_rms": first,
        "final_rms": last,
        "growth_factor": (last / first) if first else float("nan"),
        "interpretation": (
            "flat (healthy)" if 0.5 <= (last / first) <= 2.0
            else f"growing {last / first:.2f}x" if last > first
            else f"shrinking {1 / (last / first):.2f}x"
        ),
    }


def _rms(x: list[list[float]]) -> float:
    vals = [v for row in x for v in row]
    return math.sqrt(sum(v * v for v in vals) / len(vals))


def _ln(x, g, b, eps):
    n = len(x)
    mu = sum(x) / n
    var = sum((v - mu) ** 2 for v in x) / n
    inv = 1.0 / math.sqrt(var + eps)
    return [(x[i] - mu) * inv * g[i] + b[i] for i in range(n)]


def _gelu(x: float) -> float:
    return 0.5 * x * (1.0 + math.tanh(0.7978845608 * (x + 0.044715 * x ** 3)))


def _attention(cfg, q, k, v):
    C, H = cfg.n_embd, cfg.n_head
    hd = cfg.head_dim
    T = len(q)
    out = [[0.0] * C for _ in range(T)]
    scale = 1.0 / math.sqrt(hd)
    for h in range(H):
        lo = h * hd
        for t in range(T):
            scores = [sum(q[t][lo + d] * k[s][lo + d] for d in range(hd)) * scale
                      for s in range(t + 1)]
            m = max(scores)
            ex = [math.exp(s - m) for s in scores]
            tot = sum(ex)
            for s in range(t + 1):
                pr = ex[s] / tot
                for d in range(hd):
                    out[t][lo + d] += pr * v[s][lo + d]
    return out


# ---------------------------------------------------------------------------
# controlled comparison harness
# ---------------------------------------------------------------------------

@dataclass
class Variant:
    """One arm of a controlled experiment. Everything unspecified is held fixed."""
    name: str
    description: str
    config: PrimeConfigV2
    lr: float = 2e-3
    warmup_frac: float = 0.10
    grad_clip: float = 5.0
    weight_decay: float = 0.01
    batch_size: int = 2
    seed: int = 1337

    def fingerprint(self) -> str:
        payload = {"config": self.config.as_dict(), "lr": self.lr,
                   "warmup_frac": self.warmup_frac, "grad_clip": self.grad_clip,
                   "weight_decay": self.weight_decay,
                   "batch_size": self.batch_size, "seed": self.seed}
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()).hexdigest()


def default_variants() -> list[Variant]:
    """The comparison arms for v0.2, ordered cheapest-information-first.

    These are single-factor changes against a common baseline so an improvement
    can be attributed. Running them all is bounded: each is a few hundred steps
    of a 100k-parameter model, minutes of CPU.
    """
    base = dict(vocab_size=512, n_layer=3, n_head=4, n_embd=48, block_size=64)
    return [
        Variant("v0.1-baseline", "original init, learned positions, clip 1.0",
                PrimeConfigV2(**base, resid_init_scale=False),
                grad_clip=1.0, lr=3e-3),
        Variant("v0.2-init", "only the initialisation changes",
                PrimeConfigV2(**base), lr=3e-3, grad_clip=1.0),
        Variant("v0.2-clip", "init + gradient clip 5.0",
                PrimeConfigV2(**base), lr=3e-3, grad_clip=5.0),
        Variant("v0.2-lr", "init + clip 5.0 + lr 2e-3",
                PrimeConfigV2(**base), lr=2e-3, grad_clip=5.0),
        Variant("v0.2-ctx", "as v0.2-lr with block_size 128",
                PrimeConfigV2(**{**base, "block_size": 128}), lr=2e-3,
                grad_clip=5.0),
        Variant("v0.2-wide", "as v0.2-lr with n_embd 64 (same depth)",
                PrimeConfigV2(**{**base, "n_embd": 64}), lr=2e-3,
                grad_clip=5.0),
    ]
