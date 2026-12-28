"""M37: Separate init vs batch-order sensitivity + Pointer-only 3-seed stability."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m33.run_m33_suite import MATCH_0, MATCH_1, build_task_b, logits_last
from tests.m34.run_m34_suite import make_pointer_value_eps

OUT = ROOT / "docs/m37/data"
OUT.mkdir(parents=True, exist_ok=True)


def eval_ptr(k, teB):
    cm = [[0, 0], [0, 0]]
    ok = 0
    for ep in teB:
        true_idx = 0 if ep.target == MATCH_0 else 1
        lg = logits_last(k, ep.seq)
        pred = max(range(k.V), key=lambda i: lg[i])
        if pred == MATCH_0:
            cm[true_idx][0] += 1
        elif pred == MATCH_1:
            cm[true_idx][1] += 1
        if pred == ep.target:
            ok += 1
    r0 = cm[0][0] / max(cm[0][0] + cm[0][1], 1)
    r1 = cm[1][1] / max(cm[1][0] + cm[1][1], 1)
    return {"acc": ok / len(teB), "bal_acc": 0.5 * (r0 + r1), "cm": cm}


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)
    tr_ptr = make_pointer_value_eps(trB)
    tr_seq = trB + tr_ptr

    results = {"crossed_init_vs_batch": [], "pointer_only_3seed": []}

    # 1. Crossed init vs batch order on joint objective
    for init_s, batch_s in ((2, 1), (1, 2)):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=init_s)
        r = train_episodes(k, tr_seq, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=batch_s, mask="answer"))
        ev = eval_ptr(k, teB)
        ev.update({"init_seed": init_s, "batch_seed": batch_s, "loss": r["history"][-1]["train_loss"]})
        results["crossed_init_vs_batch"].append(ev)
        print("CROSSED:", ev, flush=True)
        (OUT / "m37_results.json").write_text(json.dumps(results, indent=1))

    # 2. Pointer-only across seeds 1, 2, 3
    for s in (1, 2, 3):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=s)
        r = train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=s, mask="answer"))
        ev = eval_ptr(k, teB)
        ev.update({"seed": s, "loss": r["history"][-1]["train_loss"]})
        results["pointer_only_3seed"].append(ev)
        print("PTR_ONLY:", ev, flush=True)
        (OUT / "m37_results.json").write_text(json.dumps(results, indent=1))

    print("DONE", flush=True)


if __name__ == "__main__":
    main()
