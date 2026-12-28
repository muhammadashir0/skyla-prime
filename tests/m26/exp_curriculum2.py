"""M26 Phase C (primary): does staging A->B before C/D change learnability?

Direct training (exp_direct.py, 4000 steps) gave: A=1.000, B=1.000, C=0.018, D=0.085.
So copying and previous-token selection are learnable; induction and binding retrieval are not,
when trained directly. The curriculum hypothesis is that establishing A and B first makes C/D
learnable. This script tests exactly that, with the controls the brief demands:

  * equal TARGET exposure: the curriculum's C stage is 4000 steps on C, matching the direct-C
    4000-step run (0.018). Any gain is from ordering, not from more target examples.
  * equal TOTAL compute: direct C and direct D are also run at 10000 steps, matching the
    curriculum's total update count. If direct-at-10000 also rises, the gain is compute, not order.

Arms (d=64, L=2, ctx=24, batch 8, lr 0.05, seed 1):
  directC : C x10000
  directD : D x10000
  curr    : A x2500 -> B x2500 -> C x4000 -> D x4000   (eval all tasks after every stage)

One process, sequential. Results written incrementally.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, correct_prob, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import TASKS, m25_binding_pools, task_d, uniform_chance

OUT = ROOT / "docs/m26/data"
OUT.mkdir(parents=True, exist_ok=True)
HELD, TRAIN_B = m25_binding_pools()
TASK_NAMES = ["A_identity", "B_previous", "C_induction", "D_binding"]


def train_set(task, n=3000, seed=10):
    if task == "D_binding":
        return task_d(n, seed, binding_pool=TRAIN_B)
    return TASKS[task](n, seed)


def eval_set(task, n=400):
    if task == "D_binding":
        return task_d(n, 777, binding_pool=HELD)
    return TASKS[task](n, 777)


def evaluate(k, tag):
    out = {}
    for t in TASK_NAMES:
        te = eval_set(t)
        out[t] = {"acc": accuracy(k, te),
                  "prob": sum(correct_prob(k, e) for e in te) / len(te),
                  "chance": uniform_chance(te, t)}
    print(f"  [{tag}] " + "  ".join(f"{t.split('_')[0]}={out[t]['acc']:.3f}" for t in TASK_NAMES),
          flush=True)
    return out


def fresh(seed=1):
    k = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k, seed=seed)
    return k


def stage(k, task, steps, seed):
    r = train_episodes(k, train_set(task),
                       EpisodeRun(steps=steps, batch=8, lr=0.05, seed=seed, mask="answer"))
    return r["history"][-1]["train_loss"], r["seconds"]


def main():
    results = []

    print("=== directC: C x10000 (equal-total-compute baseline for C) ===", flush=True)
    k = fresh()
    loss, secs = stage(k, "C_induction", 10000, 1)
    ev = evaluate(k, "directC")
    results.append({"arm": "directC", "steps": 10000, "train_loss": loss, "secs": round(secs),
                    "eval": ev})
    json.dump(results, open(OUT / "phaseC_curriculum2.json", "w"), indent=1)

    print("=== directD: D x10000 (equal-total-compute baseline for D) ===", flush=True)
    k = fresh()
    loss, secs = stage(k, "D_binding", 10000, 1)
    ev = evaluate(k, "directD")
    results.append({"arm": "directD", "steps": 10000, "train_loss": loss, "secs": round(secs),
                    "eval": ev})
    json.dump(results, open(OUT / "phaseC_curriculum2.json", "w"), indent=1)

    print("=== curr: A->B->C->D staged, eval after every stage ===", flush=True)
    k = fresh()
    total = 0
    for task, steps in [("A_identity", 2500), ("B_previous", 2500),
                        ("C_induction", 4000), ("D_binding", 4000)]:
        loss, secs = stage(k, task, steps, 1)
        total += steps
        ev = evaluate(k, f"curr after {task}")
        results.append({"arm": "curr", "stage": task, "stage_steps": steps,
                        "total_steps": total, "train_loss": loss, "secs": round(secs),
                        "eval": ev})
        json.dump(results, open(OUT / "phaseC_curriculum2.json", "w"), indent=1)

    print("\n=== SUMMARY ===", flush=True)
    print("directC  (C x10000):            C =", results[0]["eval"]["C_induction"]["acc"])
    print("directD  (D x10000):            D =", results[1]["eval"]["D_binding"]["acc"])
    currC = [r for r in results if r["arm"] == "curr" and r["stage"] == "C_induction"][0]
    currD = [r for r in results if r["arm"] == "curr" and r["stage"] == "D_binding"][0]
    print("curr after C (A+B+C, 9000 tot): C =", currC["eval"]["C_induction"]["acc"])
    print("curr after D (A+B+C+D,13000):   D =", currD["eval"]["D_binding"]["acc"])
    print("\nreference (direct, 4000 target steps): C=0.018  D=0.085")
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
