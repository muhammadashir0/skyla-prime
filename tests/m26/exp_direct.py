"""M26: can each building block be learned directly, with a real budget and no interference?

This is the question that reframes the milestone. Phase C's curriculum pilot gave every task
only 500-2000 steps spread over four stages, so every arm was under-trained and the comparison
measured budget starvation rather than curriculum order. Before asking whether staging helps, it
is necessary to know which blocks are learnable at all.

Config is fixed across tasks (architecture, optimiser, lr, batch, mask, context) and only the
task and the budget change. Held-out evaluation uses the declared test seeds.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import (EpisodeRun, accuracy, correct_prob,
                                        group_grad_norms, train_episodes)
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import TASKS, m25_binding_pools, task_d, uniform_chance

OUT = ROOT / "docs/m26/data"
OUT.mkdir(parents=True, exist_ok=True)
HELD, TRAIN_B = m25_binding_pools()


def ev(task, n=400):
    return (task_d(n, 777, binding_pool=HELD) if task == "D_binding"
            else TASKS[task](n, 777))


def tr(task, n=3000, seed=10):
    return (task_d(n, seed, binding_pool=TRAIN_B) if task == "D_binding"
            else TASKS[task](n, seed))


def run(task, steps, d=64, L=2, ctx=24, seed=1, lr=0.05):
    k = NativeKernel(512, d, L, ctx)
    init_kernel_weights(k, seed=seed)
    r = train_episodes(k, tr(task), EpisodeRun(steps=steps, batch=8, lr=lr, seed=seed,
                                              mask="answer"))
    te = ev(task)
    probs = [correct_prob(k, e) for e in te]
    grad = {kk: vv for kk, vv in r["history"][-1].items()
            if kk not in ("step", "train_loss", "grad_norm", "lr")}
    rec = {"task": task, "d": d, "L": L, "ctx": ctx, "steps": steps, "seed": seed,
           "lr": lr, "train_loss": r["history"][-1]["train_loss"],
           "acc": accuracy(k, te), "prob": sum(probs) / len(probs),
           "chance": uniform_chance(te, task), "secs": round(r["seconds"], 1),
           "grad": grad}
    return rec


def main():
    plan = [("A_identity", 4000), ("B_previous", 4000), ("C_induction", 4000),
            ("D_binding", 4000), ("C_induction", 12000), ("B_previous", 12000)]
    rows = []
    print(f"{'task':<12}{'steps':>7}{'train_loss':>11}{'heldout':>9}{'chance':>8}{'s':>6}",
          flush=True)
    for task, steps in plan:
        rec = run(task, steps)
        rows.append(rec)
        print(f"{task:<12}{steps:>7}{rec['train_loss']:>11.3f}{rec['acc']:>9.3f}"
              f"{rec['chance']:>8.3f}{rec['secs']:>6.0f}", flush=True)
        (OUT / "phaseC_direct.json").write_text(json.dumps(rows, indent=1))
    print("DONE")


if __name__ == "__main__":
    main()
