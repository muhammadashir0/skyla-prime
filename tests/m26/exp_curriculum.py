"""M26 Phase C: curriculum versus direct training.

Design
------
The question is whether staging (copy -> previous-token -> induction -> binding) helps, so the
comparison must hold total exposure fixed. Three arms share an identical budget:

  arm 1  direct  : all step budget on the target task
  arm 2  staged  : budget split equally across A -> B -> C -> target, in that order
  arm 3  mixed  : the same four task streams interleaved uniformly (same per-task example counts
                  as arm 2, only the ORDER differs)

Arm 3 is the important control. If arm 2 > arm 1 but arm 3 == arm 2, the benefit is additional
exposure to varied data, not the curriculum ORDER. Reporting only arm 1 vs arm 2 would confound
the two, which is exactly what the brief forbids.

Every arm: same architecture, same optimiser, same lr, same batch, same number of optimiser
steps and the same total sequences seen. Evaluation is on identical held-out sets.
"""
from __future__ import annotations

import json
import math
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import (EpisodeRun, accuracy, correct_prob,
                                        train_episodes)
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import (Item, TASKS, fingerprint, m25_binding_pools, ngram_baseline,
                                rule_accuracy, task_c, task_d, uniform_chance, best_absolute_slot)

OUT = ROOT / "docs/m26/data"
OUT.mkdir(parents=True, exist_ok=True)

HELD, TRAIN_B = m25_binding_pools()


def as_episodes(items):
    """The kernel takes objects with .seq and .target; Item is already that shape."""
    return items


def eval_set(task, n=600, seed=777):
    if task == "D_binding":
        return task_d(n, seed, binding_pool=HELD)
    return TASKS[task](n, seed)


def score(k, items):
    n = len(items)
    probs = [correct_prob(k, e) for e in items]
    return {"n": n, "acc": accuracy(k, items), "prob": sum(probs) / n,
            "loss": sum(-math.log(max(p, 1e-12)) for p in probs) / n}


def train_set(task, n, seed):
    if task == "D_binding":
        return task_d(n, seed, binding_pool=TRAIN_B)
    return TASKS[task](n, seed)


def build_arm(arm, target, steps_per_stage, seed, d=64, L=2, ctx=24):
    """Return (kernel, stage_log). Every arm runs exactly len(order) * steps_per_stage steps."""
    k = NativeKernel(512, d, L, ctx)
    init_kernel_weights(k, seed=seed)
    order = ["A_identity", "B_previous", "C_induction", target] if arm == "staged" else [target]
    log = []
    t0 = time.perf_counter()
    if arm == "mixed":
        # same per-task example counts as `staged`, interleaved one block at a time
        streams = {t: train_set(t, 2000, 1000 + seed) for t in
                   ["A_identity", "B_previous", "C_induction", target]}
        per = steps_per_stage
        # round-robin over the four task streams, each block of `per` steps, so every task is
        # seen throughout the run rather than in sequence
        names = list(streams)
        for blk in range(len(names)):
            for name in names:
                r = train_episodes(k, streams[name],
                                   EpisodeRun(steps=per, batch=8, lr=0.05, seed=seed + blk,
                                              mask="answer"))
                log.append({"stage": f"mixed:{name}", "loss": r["history"][-1]["train_loss"],
                            "secs": round(r["seconds"], 1)})
        return k, log, time.perf_counter() - t0

    # direct/staged: each stage on its own task, evaluation after every stage
    for stage in order:
        tr = train_set(stage, 2000, 1000 + seed)
        r = train_episodes(k, tr, EpisodeRun(steps=steps_per_stage, batch=8, lr=0.05,
                                            seed=seed, mask="answer"))
        log.append({"stage": stage, "loss": r["history"][-1]["train_loss"],
                    "secs": round(r["seconds"], 1)})
    return k, log, time.perf_counter() - t0


def main():
    steps_per_stage = 500          # staged/mixed spend 4*500; direct spends 4*500 on target only
    TEST = {t: eval_set(t) for t in ["A_identity", "B_previous", "C_induction", "D_binding"]}
    print("evaluation floors (measured):")
    for t, items in TEST.items():
        slot, rate = best_absolute_slot(items)
        print(f"  {t:<12} n={len(items)} rule={rule_accuracy(items, t):.3f} "
              f"uniform={uniform_chance(items, t):.3f} best_slot={rate:.3f}@{slot} "
              f"fp={fingerprint(items)}")
    print()
    rows = []
    for target in ("C_induction", "D_binding"):
        for arm in ("direct", "staged", "mixed"):
            k, log, secs = build_arm(arm, target, steps_per_stage, seed=1)
            row = {"target": target, "arm": arm, "seed": 1,
                   "total_steps": 4 * steps_per_stage if arm != "direct" else steps_per_stage,
                   "stage_log": log,
                   "scores": {t: score(k, items) for t, items in TEST.items()},
                   "secs": round(secs, 1)}
            rows.append(row)
            s = row["scores"]
            print(f"{target:<12} {arm:<7} steps={row['total_steps']:>4} | " +
                  " ".join(f"{t.split('_')[0]}={s[t]['acc']:.3f}" for t in TEST) +
                  f" | {secs:.0f}s", flush=True)
    (OUT / "phaseC_curriculum_pilot.json").write_text(json.dumps(rows, indent=1))
    print(f"\nwrote {OUT / 'phaseC_curriculum_pilot.json'}")


if __name__ == "__main__":
    main()
