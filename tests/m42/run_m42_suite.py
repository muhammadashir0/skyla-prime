"""M42: Frozen-backbone linear readout probe on trapped (seed 3) vs recovered (seed 1)."""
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
from tests.m41.run_m41_suite import auroc

OUT = ROOT / "docs/m42/data"
OUT.mkdir(parents=True, exist_ok=True)


def fit_linear_probe(X_tr, y_tr, X_te, y_te, steps=300, lr=0.05):
    """Fit a 2-class logistic regression probe on frozen representations."""
    d = len(X_tr[0])
    w = [0.0] * d
    b = 0.0
    n = len(X_tr)
    for _ in range(steps):
        gw = [0.0] * d
        gb = 0.0
        for x, y in zip(X_tr, y_tr):
            z = sum(wi * xi for wi, xi in zip(w, x)) + b
            z = max(-20.0, min(20.0, z))
            p = 1.0 / (1.0 + math.exp(-z))
            err = p - y
            gb += err
            for j in range(d):
                gw[j] += err * x[j]
        for j in range(d):
            w[j] -= lr * (gw[j] / n + 1e-4 * w[j])
        b -= lr * (gb / n)

    scores = [sum(wi * xi for wi, xi in zip(w, x)) + b for x in X_te]
    tp = sum(1 for s, y in zip(scores, y_te) if y == 1 and s >= 0)
    fn = sum(1 for s, y in zip(scores, y_te) if y == 1 and s < 0)
    tn = sum(1 for s, y in zip(scores, y_te) if y == 0 and s < 0)
    fp = sum(1 for s, y in zip(scores, y_te) if y == 0 and s >= 0)
    r0 = tp / max(tp + fn, 1)
    r1 = tn / max(tn + fp, 1)
    return {
        "probe_acc": (tp + tn) / len(y_te),
        "probe_bal_acc": 0.5 * (r0 + r1),
        "probe_auroc": auroc(scores, y_te),
        "cm": [[tp, fn], [fp, tn]],
    }


def extract(k, eps):
    X, y = [], []
    for ep in eps:
        lg = logits_last(k, ep.seq)
        # normalize logits for stable linear probe
        m = sum(lg) / len(lg)
        X.append([v - m for v in lg])
        y.append(1 if ep.target == MATCH_0 else 0)
    return X, y


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    valB = build_task_b(400, 555, exclude_seqs=trB_seqs)
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    res = {}
    for seed, label in ((3, "trapped_seed3"), (1, "recovered_seed1")):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=seed)
        r = train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=seed, mask="answer"))
        X_val, y_val = extract(k, valB)
        X_te, y_te = extract(k, teB)
        probe = fit_linear_probe(X_val, y_val, X_te, y_te)
        res[label] = {"train_loss": r["history"][-1]["train_loss"], "probe": probe}
        print(label, res[label], flush=True)
        (OUT / "m42_results.json").write_text(json.dumps(res, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
