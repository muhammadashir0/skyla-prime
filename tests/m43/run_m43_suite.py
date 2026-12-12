"""M43: Layerwise separability audit + intermediate query-key supervision experiment."""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m33.run_m33_suite import MATCH_0, MATCH_1, build_task_b, logits_last
from tests.m41.run_m41_suite import auroc

OUT = ROOT / "docs/m43/data"
OUT.mkdir(parents=True, exist_ok=True)


def fit_probe_audited(X_tr, y_tr, X_val, y_val, X_te, y_te, steps=300, lr=0.05):
    d = len(X_tr[0])
    w = [0.0] * d
    b = 0.0
    n = len(X_tr)
    for _ in range(steps):
        gw = [0.0] * d
        gb = 0.0
        for x, y in zip(X_tr, y_tr):
            z = max(-20.0, min(20.0, sum(wi * xi for wi, xi in zip(w, x)) + b))
            p = 1.0 / (1.0 + math.exp(-z))
            err = p - y
            gb += err
            for j in range(d):
                gw[j] += err * x[j]
        for j in range(d):
            w[j] -= lr * (gw[j] / n + 1e-4 * w[j])
        b -= lr * (gb / n)

    def eval_split(X, y):
        scores = [sum(wi * xi for wi, xi in zip(w, x)) + b for x in X]
        loss = sum(
            -y_i * math.log(max(1e-9, 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, s))))))
            - (1 - y_i) * math.log(max(1e-9, 1.0 - 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, s))))))
            for s, y_i in zip(scores, y)
        ) / len(y)
        tp = sum(1 for s, yi in zip(scores, y) if yi == 1 and s >= 0)
        fn = sum(1 for s, yi in zip(scores, y) if yi == 1 and s < 0)
        tn = sum(1 for s, yi in zip(scores, y) if yi == 0 and s < 0)
        fp = sum(1 for s, yi in zip(scores, y) if yi == 0 and s >= 0)
        r0 = tp / max(tp + fn, 1)
        r1 = tn / max(tn + fp, 1)
        return {
            "loss": loss,
            "acc": (tp + tn) / len(y),
            "bal_acc": 0.5 * (r0 + r1),
            "auroc": auroc(scores, y),
            "inv_auroc": auroc([-s for s in scores], y),
            "cm": [[tp, fn], [fp, tn]],
        }

    return {
        "w_norm": math.sqrt(sum(wi * wi for wi in w)),
        "train": eval_split(X_tr, y_tr),
        "val": eval_split(X_val, y_val),
        "test": eval_split(X_te, y_te),
    }


def extract_logits(k, eps):
    X, y = [], []
    for ep in eps:
        lg = logits_last(k, ep.seq)
        m = sum(lg) / len(lg)
        X.append([v - m for v in lg])
        y.append(1 if ep.target == MATCH_0 else 0)
    return X, y


def eval_native_ptr(k, eps):
    tp = fn = tn = fp = 0
    scores, labels = [], []
    for ep in eps:
        lg = logits_last(k, ep.seq)
        margin = lg[MATCH_0] - lg[MATCH_1]
        pred = MATCH_0 if margin >= 0 else MATCH_1
        y = 1 if ep.target == MATCH_0 else 0
        scores.append(margin)
        labels.append(y)
        if y == 1:
            if pred == MATCH_0: tp += 1
            else: fn += 1
        else:
            if pred == MATCH_1: tn += 1
            else: fp += 1
    r0 = tp / max(tp + fn, 1)
    r1 = tn / max(tn + fp, 1)
    return {
        "ptr_acc": (tp + tn) / len(eps),
        "ptr_bal_acc": 0.5 * (r0 + r1),
        "ptr_auroc": auroc(scores, labels),
        "cm": [[tp, fn], [fp, tn]],
    }


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    valB = build_task_b(400, 555, exclude_seqs=trB_seqs)
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)
    val_tr = valB[:200]
    val_va = valB[200:]

    res = {}
    # Phase A: M42 probe reproduction & convergence/polarity audit
    for seed, label in ((3, "trapped_seed3"), (1, "recovered_seed1")):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=seed)
        train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=seed, mask="answer"))
        X_tr, y_tr = extract_logits(k, val_tr)
        X_va, y_va = extract_logits(k, val_va)
        X_te, y_te = extract_logits(k, teB)
        res[label] = {
            "native": eval_native_ptr(k, teB),
            "probe_audit": fit_probe_audited(X_tr, y_tr, X_va, y_va, X_te, y_te),
        }
        print(label, "native:", res[label]["native"], flush=True)
        print(label, "probe_test:", res[label]["probe_audit"]["test"], flush=True)

    # Shortcut / random-label control on recovered_seed1
    rng = random.Random(42)
    y_rand = [rng.randint(0, 1) for _ in y_tr]
    res["random_label_control"] = fit_probe_audited(X_tr, y_rand, X_va, y_va, X_te, y_te)["test"]
    print("random_label_control:", res["random_label_control"], flush=True)

    (OUT / "m43_results.json").write_text(json.dumps(res, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
