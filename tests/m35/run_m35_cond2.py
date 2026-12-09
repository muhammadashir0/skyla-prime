"""M35: Autonomous pointer-then-value generation (Joint sequential objective)."""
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

OUT = ROOT / "docs/m35/data"
OUT.mkdir(parents=True, exist_ok=True)


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    tr_ptr = make_pointer_value_eps(trB)
    tr_seq = trB + tr_ptr

    k = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k, seed=1)
    r = train_episodes(k, tr_seq, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))

    ptr_ok, tf_ok, auto_ok = 0, 0, 0
    given_corr_ptr_ok, given_corr_ptr_n = 0, 0
    given_wrong_ptr_ok, given_wrong_ptr_n = 0, 0
    auto_switch_ok = 0

    for ep in teB:
        k0, v0 = ep.pairs[0]
        k1, v1 = ep.pairs[1]
        true_ptr = ep.target
        true_val = v0 if true_ptr == MATCH_0 else v1

        # 1. Predict pointer
        lg_p = logits_last(k, ep.seq)
        pred_ptr = max(range(k.V), key=lambda i: lg_p[i])
        if pred_ptr == true_ptr:
            ptr_ok += 1

        # 2. Teacher-forced value
        lg_tf = logits_last(k, ep.seq + [true_ptr])
        pred_tf = max(range(k.V), key=lambda i: lg_tf[i])
        if pred_tf == true_val:
            tf_ok += 1

        # 3. Autonomous value (using pred_ptr)
        if pred_ptr == true_ptr:
            pred_auto = pred_tf
            given_corr_ptr_n += 1
            if pred_auto == true_val:
                given_corr_ptr_ok += 1
        else:
            lg_a = logits_last(k, ep.seq + [pred_ptr])
            pred_auto = max(range(k.V), key=lambda i: lg_a[i])
            given_wrong_ptr_n += 1
            if pred_auto == true_val:
                given_wrong_ptr_ok += 1

        if pred_auto == true_val:
            auto_ok += 1

        # 4. Paired query-switch autonomous
        s0 = ep.seq[:5] + [k0]
        pp0 = max(range(k.V), key=lambda i: logits_last(k, s0)[i])
        pv0 = max(range(k.V), key=lambda i: logits_last(k, s0 + [pp0])[i])

        s1 = ep.seq[:5] + [k1]
        pp1 = max(range(k.V), key=lambda i: logits_last(k, s1)[i])
        pv1 = max(range(k.V), key=lambda i: logits_last(k, s1 + [pp1])[i])
        if pv0 == v0 and pv1 == v1:
            auto_switch_ok += 1

    n = len(teB)
    res = {
        "n": n,
        "train_loss": r["history"][-1]["train_loss"],
        "secs": round(r["seconds"], 1),
        "pointer_acc": ptr_ok / n,
        "teacher_forced_value_acc": tf_ok / n,
        "autonomous_value_acc": auto_ok / n,
        "autonomous_given_correct_ptr": given_corr_ptr_ok / max(given_corr_ptr_n, 1),
        "autonomous_given_wrong_ptr": given_wrong_ptr_ok / max(given_wrong_ptr_n, 1),
        "autonomous_both_correct_switch": auto_switch_ok / n,
    }
    print("M35_RESULT:", json.dumps(res, indent=1), flush=True)
    (OUT / "m35_results.json").write_text(json.dumps(res, indent=1))
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
