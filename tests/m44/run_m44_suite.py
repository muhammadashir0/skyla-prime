"""M44: Position-wise & query-key relational separability in trapped (seed 3) vs recovered (seed 1)."""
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
from tests.m33.run_m33_suite import MATCH_0, MATCH_1, build_task_b
from tests.m41.run_m41_suite import auroc
from tests.m43.run_m43_suite import fit_probe_audited

OUT = ROOT / "docs/m44/data"
OUT.mkdir(parents=True, exist_ok=True)


def center(v):
    m = sum(v) / len(v)
    return [x - m for x in v]


def extract_positions(k, eps):
    """Extract centered logits at key0 (pos 1), key1 (pos 4), query (pos -2), final_ptr (pos -1) in 1 forward pass."""
    pos_feats = {"key0": [], "key1": [], "query": [], "final_ptr": []}
    rel_feats = []  # shared candidate-scoring: [q - k0] vs [q - k1]
    y = []
    for ep in eps:
        logits_all = k.forward(ep.seq, want_logits=True)
        k0 = center(logits_all[1])
        k1 = center(logits_all[4])
        q = center(logits_all[-2])
        fp = center(logits_all[-1])
        pos_feats["key0"].append(k0)
        pos_feats["key1"].append(k1)
        pos_feats["query"].append(q)
        pos_feats["final_ptr"].append(fp)
        # Relational difference: (q - k0)^2 - (q - k1)^2 per dim (shared symmetric scoring)
        rel_feats.append([(qi - k0i) ** 2 - (qi - k1i) ** 2 for qi, k0i, k1i in zip(q, k0, k1)])
        y.append(1 if ep.target == MATCH_0 else 0)
    return pos_feats, rel_feats, y


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    valB = build_task_b(400, 555, exclude_seqs=trB_seqs)
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    res = {}
    for seed, label in ((3, "trapped_seed3"), (1, "recovered_seed1")):
        k = NativeKernel(512, 64, 2, 24)
        init_kernel_weights(k, seed=seed)
        train_episodes(k, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=seed, mask="answer"))

        pf_val, rf_val, y_val = extract_positions(k, valB)
        pf_te, rf_te, y_te = extract_positions(k, teB)

        model_res = {"positions": {}, "relational": None}
        for pos in ("key0", "key1", "query", "final_ptr"):
            p = fit_probe_audited(
                pf_val[pos][:200], y_val[:200],
                pf_val[pos][200:], y_val[200:],
                pf_te[pos], y_te,
            )
            model_res["positions"][pos] = p["test"]
            print(f"{label} [{pos}]: acc={p['test']['acc']:.4f} bal={p['test']['bal_acc']:.4f} auroc={p['test']['auroc']:.4f}", flush=True)

        pr = fit_probe_audited(
            rf_val[:200], y_val[:200],
            rf_val[200:], y_val[200:],
            rf_te, y_te,
        )
        model_res["relational"] = pr["test"]
        print(f"{label} [relational]: acc={pr['test']['acc']:.4f} bal={pr['test']['bal_acc']:.4f} auroc={pr['test']['auroc']:.4f}", flush=True)
        res[label] = model_res
        (OUT / "m44_results.json").write_text(json.dumps(res, indent=1))

    print("DONE", flush=True)


if __name__ == "__main__":
    main()
