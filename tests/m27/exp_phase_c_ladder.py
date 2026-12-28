"""M27 Phase C: Decompose the induction task into:
  - Task 2: Repeated-symbol matching (binary: does query x appear in the randomized prefix?)
  - Task 3: Short-context, small-vocab continuation retrieval (A B ... A -> B with n_sym=8, max_prefix=2, max_gap=2)
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m25.retrieval_v2 import Episode
from tests.m26.tasks_v1 import task_c
SYM_OFFSET = 10

OUT = ROOT / "docs/m27/data"
OUT.mkdir(parents=True, exist_ok=True)
QUERY_MATCH = 3


def task_2_match(n: int, seed: int, n_sym: int = 24, min_len: int = 3, max_len: int = 8):
    rng = random.Random(seed)
    pool = list(range(SYM_OFFSET, SYM_OFFSET + n_sym))
    eps = []
    for i in range(n):
        L = rng.randint(min_len, max_len)
        ctx = rng.sample(pool, L)
        if i % 2 == 0:
            q = rng.choice(ctx)
            target = 101  # YES
        else:
            q = rng.choice([s for s in pool if s not in ctx])
            target = 100  # NO
        eps.append(Episode(seq=ctx + [QUERY_MATCH, q], target=target, query=q, pairs=[]))
    return eps


def main():
    rows = []

    # Task 2: Repeated-symbol matching
    tr2 = task_2_match(3000, 10)
    te2 = task_2_match(400, 777)
    k2 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k2, seed=1)
    r2 = train_episodes(k2, tr2, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    rec2 = {
        "task": "Task2_match",
        "steps": 4000,
        "train_loss": r2["history"][-1]["train_loss"],
        "heldout_acc": accuracy(k2, te2),
        "chance": 0.500,
        "secs": round(r2["seconds"], 1),
    }
    rows.append(rec2)
    print(rec2, flush=True)

    # Task 3: Short, small-vocab continuation retrieval
    tr3 = task_c(3000, 10, n_sym=8, max_prefix=2, max_gap=2)
    te3 = task_c(400, 777, n_sym=8, max_prefix=2, max_gap=2)
    k3 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k3, seed=1)
    r3 = train_episodes(k3, tr3, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    rec3 = {
        "task": "Task3_short_induction",
        "steps": 4000,
        "train_loss": r3["history"][-1]["train_loss"],
        "heldout_acc": accuracy(k3, te3),
        "chance": 1.0 / 8,
        "secs": round(r3["seconds"], 1),
    }
    rows.append(rec3)
    print(rec3, flush=True)

    (OUT / "phaseC_ladder.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
