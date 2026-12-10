"""M41: Pointer-logit separability (AUROC) + validation-only calibration on trapped Seed 3."""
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
from tests.m33.run_m33_suite import MATCH_0, MATCH_1, build_task_b, logits_last

OUT = ROOT / "docs/m41/data"
OUT.mkdir(parents=True, exist_ok=True)


def auroc(scores: list[float], labels: list[int]) -> float:
    pos = [s for s, y in zip(scores, labels) if y == 1]
    neg = [s for s, y in zip(scores, labels) if y == 0]
    if not pos or not neg:
        return 0.5
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (len(pos) * len(neg))


def eval_margins(k, eps):
    scores, labels = [], []
    for ep in eps:
        lg = logits_last(k, ep.seq)
        scores.append(lg[MATCH_0] - lg[MATCH_1])
        labels.append(1 if ep.target == MATCH_0 else 0)
    m0 = [s for s, y in zip(scores, labels) if y == 1]
    m1 = [s for s, y in zip(scores, labels) if y == 0]
    mean0 = sum(m0) / len(m0)
    mean1 = sum(m1) / len(m1)
    std0 = math.sqrt(sum((x - mean0) ** 2 for x in m0) / len(m0))
    std1 = math.sqrt(sum((x - mean1) ** 2 for x in m1) / len(m1))
    return {
        "n": len(eps),
        "auroc": auroc(scores, labels),
        "mean_margin_m0": mean0,
        "std_margin_m0": std0,
        "mean_margin_m1": mean1,
        "std_margin_m1": std1,
        "scores": scores,
        "labels": labels,
    }


def bal_acc_at_thresh(scores, labels, thresh):
    tp = sum(1 for s, y in zip(scores, labels) if y == 1 and s >= thresh)
    fn = sum(1 for s, y in zip(scores, labels) if y == 1 and s < thresh)
    tn = sum(1 for s, y in zip(scores, labels) if y == 0 and s < thresh)
    fp = sum(1 for s, y in zip(scores, labels) if y == 0 and s >= thresh)
    r0 = tp / max(tp + fn, 1)
    r1 = tn / max(tn + fp, 1)
    acc = (tp + tn) / len(labels)
    return {"acc": acc, "bal_acc": 0.5 * (r0 + r1), "r0": r0, "r1": r1}


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    valB = build_task_b(400, 555, exclude_seqs=trB_seqs)
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    k = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k, seed=3)
    r = train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=3, mask="answer"))

    val_m = eval_margins(k, valB)
    te_m = eval_margins(k, teB)

    # Best threshold on val
    best_t, best_bal = 0.0, -1.0
    for t in sorted(set(val_m["scores"])):
        b = bal_acc_at_thresh(val_m["scores"], val_m["labels"], t)["bal_acc"]
        if b > best_bal:
            best_bal, best_t = b, t

    te_argmax = bal_acc_at_thresh(te_m["scores"], te_m["labels"], 0.0)
    te_cal = bal_acc_at_thresh(te_m["scores"], te_m["labels"], best_t)

    res = {
        "train_loss": r["history"][-1]["train_loss"],
        "val_auroc": val_m["auroc"],
        "test_auroc": te_m["auroc"],
        "test_margin_m0": [val_m["mean_margin_m0"], val_m["std_margin_m0"]],
        "test_margin_m1": [val_m["mean_margin_m1"], val_m["std_margin_m1"]],
        "val_best_thresh": best_t,
        "val_best_bal_acc": best_bal,
        "test_at_argmax_0": te_argmax,
        "test_at_val_thresh": te_cal,
    }
    print("M41_RESULT:", json.dumps(res, indent=1), flush=True)
    (OUT / "m41_results.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
