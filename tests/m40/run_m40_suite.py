"""M40: Learning-rate sensitivity on trapped Seed 3 (trB, 4000 steps)."""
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

OUT = ROOT / "docs/m40/data"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    rows = []
    for lr in (0.02, 0.10):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=3)
        r = train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=lr, seed=3, mask="answer"))
        ev = eval_ptr(k, teB)
        ev.update({"seed": 3, "lr": lr, "steps": 4000, "loss": r["history"][-1]["train_loss"]})
        rows.append(ev)
        print("LR_TEST:", ev, flush=True)
        (OUT / "m40_results.json").write_text(json.dumps(rows, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
