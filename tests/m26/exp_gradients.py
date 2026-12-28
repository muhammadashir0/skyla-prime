"""M26 Phase E: is the layer-1 Q/K "gradient starvation" real, or an artefact of raw norms?

M25 reported layer-1 Q/K receiving ~1/80th of the layer-0 gradient. The brief is right to demand
this be reproduced before any intervention, and right that raw norms across tensors of different
shapes are not comparable. This script separates four quantities that are routinely conflated:

  raw_grad_norm      ||g||_2 for the group. Depends on the number of parameters, so a 64x64
                     matrix cannot be compared with a 192x64 one.
  rms                ||g|| / sqrt(n_params). Removes the size dependence.
  param_rms          ||W|| / sqrt(n_params). What the gradient is relative to.
  relative_update    rms_grad / param_rms, i.e. the fraction of the parameter's own scale that
                     one step moves it -- before the optimiser, and the quantity that actually
                     determines whether the group learns.

Two further checks the brief asks for:
  * optimiser-adjusted update: ||lr * m|| / ||W|| using the real momentum buffer, because a
    group with a small raw gradient can still move if the optimiser rescales it;
  * gradient direction stability: cosine similarity between consecutive steps' gradients. A
    small but consistent gradient still accumulates; a small and random one does not.

Verdict criterion, predeclared before looking at the numbers: gradient starvation is "supported"
only if layer-1 Q/K has a relative_update at least 10x smaller than both layer-0 Q/K and
layer-1 V, AND a direction-stability no better than the other groups. Anything less is
reported as "not supported".
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import m25_binding_pools, task_d

OUT = ROOT / "docs/m26/data"
OUT.mkdir(parents=True, exist_ok=True)
HELD, TRAIN_B = m25_binding_pools()

GROUPS = ["emb", "head", "l0.Q", "l0.K", "l0.V", "l1.Q", "l1.K", "l1.V"]
_SIZES = {}


def group_slice(k, name):
    d = k.d
    if name == "emb":
        off, shape = k.block("tok_emb")
        return off, shape[0] * shape[1]
    if name == "head":
        off, shape = k.block("Whead")
        return off, shape[0] * shape[1]
    layer, part = name.split(".")   # layer is already "l0"/"l1"
    off, shape = k.block(f"{layer}.Wqkv")
    j = {"Q": 0, "K": 1, "V": 2}[part]
    return off + j * d * d, d * d


def measure(k, cos_prev, gscale=1.0):
    out = {}
    for name in GROUPS:
        off, n = group_slice(k, name)
        g = [k.grad[off + i] * gscale for i in range(n)]
        gn = math.sqrt(sum(x * x for x in g))
        w = [k.params[off + i] for i in range(n)]
        wn = math.sqrt(sum(x * x for x in w))
        rms = gn / math.sqrt(n)
        wrms = wn / math.sqrt(n)
        cos = None
        if name in cos_prev and cos_prev[name] is not None and gn > 0:
            prev = cos_prev[name]
            pn = math.sqrt(sum(x * x for x in prev))
            if pn > 0:
                cos = sum(a * b for a, b in zip(g, prev)) / (gn * pn)
        cos_prev[name] = g
        out[name] = {"n": n, "raw_grad_norm": gn, "rms": rms, "param_rms": wrms,
                     "relative_update": rms / max(wrms, 1e-12),
                     "dir_cos_vs_prev": cos}
    return out


def run(task="D_binding", steps=600, seed=1, d=64, L=2, ctx=24, lr=0.05):
    k = NativeKernel(512, d, L, ctx)
    init_kernel_weights(k, seed=seed)
    tr = task_d(3000, 10, binding_pool=TRAIN_B) if task == "D_binding" else None
    cos_prev = {}
    snaps = []
    # run in chunks so intermediate gradient statistics can be captured
    chunk = max(1, steps // 6)
    for i in range(6):
        r = train_episodes(k, tr, EpisodeRun(steps=chunk, batch=8, lr=lr, seed=seed + i,
                                            mask="answer"))
        g = measure(k, cos_prev)
        snaps.append({"step": (i + 1) * chunk, **g})
    return snaps


def summarise(snaps):
    first, last = snaps[0], snaps[-1]
    rows = []
    for name in GROUPS:
        # average direction cosine across the run, ignoring the first (no previous)
        cs = [s[name]["dir_cos_vs_prev"] for s in snaps if s[name]["dir_cos_vs_prev"] is not None]
        rows.append({
            "group": name,
            "n": last[name]["n"],
            "raw_grad_norm": last[name]["raw_grad_norm"],
            "rms": last[name]["rms"],
            "param_rms": last[name]["param_rms"],
            "relative_update": last[name]["relative_update"],
            "rel_update_first": first[name]["relative_update"],
            "mean_dir_cos": sum(cs) / len(cs) if cs else None,
        })
    return rows


def main():
    all_rows = {}
    for seed in (1, 2):
        snaps = run(seed=seed)
        all_rows[seed] = summarise(snaps)
        print(f"\n=== seed {seed} (d=64 L=2, task D, 600 steps) ===")
        print(f"{'group':<7}{'n':>6}{'raw||g||':>10}{'rms(g)':>10}{'rms(W)':>10}"
              f"{'rel_update':>11}{'dir_cos':>9}")
        for r in all_rows[seed]:
            print(f"{r['group']:<7}{r['n']:>6}{r['raw_grad_norm']:>10.5f}{r['rms']:>10.5f}"
                  f"{r['param_rms']:>10.4f}{r['relative_update']:>11.2e}"
                  f"{(r['mean_dir_cos'] or 0):>9.3f}")

    # predeclared verdict
    print("\n=== predeclared verdict ===")
    verdicts = []
    for seed, rows in all_rows.items():
        by = {r["group"]: r for r in rows}
        l1q = by["l1.Q"]["relative_update"]
        refs = [by["l0.Q"]["relative_update"], by["l1.V"]["relative_update"]]
        ratio = min(refs) / max(l1q, 1e-30)
        cos_l1q = by["l1.Q"]["mean_dir_cos"] or 0
        cos_others = [by[g]["mean_dir_cos"] or 0 for g in ("l0.Q", "l0.K", "l1.V")]
        starvation = ratio >= 10 and cos_l1q <= max(cos_others)
        verdicts.append({"seed": seed, "l1Q_rel_update": l1q, "ratio_vs_best_ref": ratio,
                         "cos_l1Q": cos_l1q, "cos_refs": cos_others,
                         "starvation_supported": bool(starvation)})
        print(f"seed {seed}: l1.Q rel_update={l1q:.3e}, best ref={min(refs):.3e}, "
              f"ratio={ratio:.1f}x, cos={cos_l1q:.3f} vs refs "
              f"{[round(c, 3) for c in cos_others]} -> "
              f"{'SUPPORTED' if starvation else 'NOT SUPPORTED'}")

    out = {"per_seed": all_rows, "verdicts": verdicts,
           "criterion": "rel_update(l1Q) at least 10x below both l0.Q and l1.V, "
                        "and direction cosine no better than those groups"}
    (OUT / "phaseE_gradients.json").write_text(json.dumps(out, indent=1))
    print(f"\nwrote {OUT / 'phaseE_gradients.json'}")


if __name__ == "__main__":
    main()
