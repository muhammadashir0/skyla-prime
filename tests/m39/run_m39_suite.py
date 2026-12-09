"""M39: Does extending training to 8000 steps allow collapsed seeds (2 & 3) to recover?"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m33.run_m33_suite import build_task_b
from tests.m37.run_m37_suite import eval_ptr

OUT = ROOT / "docs/m39/data"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    rows = []
    for seed in (2, 3):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=seed)
        r1 = train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=seed, mask="answer"))
        ev4k = eval_ptr(k, teB)
        r2 = train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=seed + 100, mask="answer"))
        ev8k = eval_ptr(k, teB)
        rec = {
            "seed": seed,
            "at_4k": ev4k,
            "loss_4k": r1["history"][-1]["train_loss"],
            "at_8k": ev8k,
            "loss_8k": r2["history"][-1]["train_loss"],
        }
        rows.append(rec)
        print("SEED:", rec, flush=True)
        (OUT / "m39_results.json").write_text(json.dumps(rows, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
