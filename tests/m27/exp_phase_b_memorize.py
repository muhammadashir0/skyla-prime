"""M27 Phase B: Can SKYLA memorize a small fixed set of Task C induction examples?"""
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
    te = task_c(400, 777)
    rows = []
    for n_train in (8, 64):
        tr = task_c(n_train, 10)
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=1)
        r = train_episodes(k, tr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
        tr_acc = accuracy(k, tr)
        te_acc = accuracy(k, te)
        rec = {
            "n_train": n_train,
            "steps": 4000,
            "train_loss": r["history"][-1]["train_loss"],
            "train_acc": tr_acc,
            "heldout_acc": te_acc,
            "secs": round(r["seconds"], 1),
        }
        rows.append(rec)
        print(rec, flush=True)
    (OUT / "phaseB_memorize.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
