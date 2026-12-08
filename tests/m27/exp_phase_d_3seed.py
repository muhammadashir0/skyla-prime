"""M27 Phase D: 3-seed learning curves on full Task C (4000 and 10000 steps)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import task_c

OUT = ROOT / "docs/m27/data"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    tr = task_c(3000, 10)
    te = task_c(400, 777)
    rows = []
    for seed in (1, 2, 3):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=seed)
        r1 = train_episodes(k, tr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=seed, mask="answer"))
        acc_4k = accuracy(k, te)
        r2 = train_episodes(k, tr, EpisodeRun(steps=6000, batch=8, lr=0.05, seed=seed + 100, mask="answer"))
        acc_10k = accuracy(k, te)
        rec = {
            "seed": seed,
            "acc_4k": acc_4k,
            "loss_4k": r1["history"][-1]["train_loss"],
            "acc_10k": acc_10k,
            "loss_10k": r2["history"][-1]["train_loss"],
            "secs": round(r1["seconds"] + r2["seconds"], 1),
        }
        rows.append(rec)
        print(rec, flush=True)
        (OUT / "phaseD_3seed.json").write_text(json.dumps(rows, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
