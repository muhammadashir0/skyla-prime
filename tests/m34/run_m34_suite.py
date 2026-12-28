"""M34: Oracle-pointer value routing + Autonomous pointer-then-value composition."""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m25.retrieval_v2 import Episode
from tests.m33.run_m33_suite import MATCH_0, MATCH_1, build_task_b, logits_last

OUT = ROOT / "docs/m34/data"
OUT.mkdir(parents=True, exist_ok=True)


def make_pointer_value_eps(base_eps: list[Episode]):
    """From Task B episodes [k0, v0, k1, v1, QUERY, qk] -> MATCH_pos, build pointer->value episodes."""
    out = []
    for ep in base_eps:
        pos = 0 if ep.target == MATCH_0 else 1
        val = ep.pairs[pos][1]
        seq = list(ep.seq) + [ep.target]
        out.append(Episode(seq=seq, target=val, query=ep.query, pairs=ep.pairs))
    return out


def main():
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)

    tr_ptr = make_pointer_value_eps(trB)
    te_ptr = make_pointer_value_eps(teB)

    # Condition 1: Oracle-pointer -> Value
    k_ora = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k_ora, seed=1)
    r_ora = train_episodes(k_ora, tr_ptr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    ora_acc = accuracy(k_ora, te_ptr)

    # Paired query-switch + pointer-corruption on k_ora
    ora_switch_ok, cf_ptr_follow = 0, 0
    for ep in teB:
        k0, v0 = ep.pairs[0]
        k1, v1 = ep.pairs[1]
        lg0 = logits_last(k_ora, ep.seq[:5] + [k0, MATCH_0])
        lg1 = logits_last(k_ora, ep.seq[:5] + [k1, MATCH_1])
        p0 = max(range(k_ora.V), key=lambda i: lg0[i])
        p1 = max(range(k_ora.V), key=lambda i: lg1[i])
        if p0 == v0 and p1 == v1:
            ora_switch_ok += 1
        # Corrupt pointer: pass MATCH_1 with query k0 -> should follow pointer to v1
        lg_cor = logits_last(k_ora, ep.seq[:5] + [k0, MATCH_1])
        p_cor = max(range(k_ora.V), key=lambda i: lg_cor[i])
        if p_cor == v1:
            cf_ptr_follow += 1

    cond1 = {
        "oracle_pointer_acc": ora_acc,
        "oracle_both_correct_switch": ora_switch_ok / len(teB),
        "cf_corrupt_pointer_follows_pos": cf_ptr_follow / len(teB),
        "loss": r_ora["history"][-1]["train_loss"],
    }
    print("COND1_ORACLE_POINTER:", cond1, flush=True)

    # Condition 2: Sequential pointer-and-value objective (Arm C)
    tr_seq = trB + tr_ptr
    k_seq = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k_seq, seed=1)
    r_seq = train_episodes(k_seq, tr_seq, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))

    ptr_acc = accuracy(k_seq, teB)
    tf_val_acc = accuracy(k_seq, te_ptr)

    # Autoregressive evaluation: predict pointer first, feed predicted pointer, then predict value
    auto_ok, auto_switch_ok = 0, 0
    for ep in teB:
        k0, v0 = ep.pairs[0]
        k1, v1 = ep.pairs[1]

        # Single-query autoregressive
        lg_p = logits_last(k_seq, ep.seq)
        pred_ptr = max(range(k_seq.V), key=lambda i: lg_p[i])
        lg_v = logits_last(k_seq, ep.seq + [pred_ptr])
        pred_val = max(range(k_seq.V), key=lambda i: lg_v[i])
        true_val = ep.pairs[0 if ep.target == MATCH_0 else 1][1]
        if pred_val == true_val:
            auto_ok += 1

        # Paired query-switch autoregressive
        s0 = ep.seq[:5] + [k0]
        pp0 = max(range(k_seq.V), key=lambda i: logits_last(k_seq, s0)[i])
        pv0 = max(range(k_seq.V), key=lambda i: logits_last(k_seq, s0 + [pp0])[i])

        s1 = ep.seq[:5] + [k1]
        pp1 = max(range(k_seq.V), key=lambda i: logits_last(k_seq, s1)[i])
        pv1 = max(range(k_seq.V), key=lambda i: logits_last(k_seq, s1 + [pp1])[i])
        if pv0 == v0 and pv1 == v1:
            auto_switch_ok += 1

    cond2 = {
        "pointer_acc": ptr_acc,
        "teacher_forced_value_acc": tf_val_acc,
        "autonomous_value_acc": auto_ok / len(teB),
        "autonomous_both_correct_switch": auto_switch_ok / len(teB),
        "loss": r_seq["history"][-1]["train_loss"],
    }
    print("COND2_AUTONOMOUS_SEQ:", cond2, flush=True)

    res = {"cond1_oracle_pointer": cond1, "cond2_autonomous_seq": cond2}
    (OUT / "m34_results.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
