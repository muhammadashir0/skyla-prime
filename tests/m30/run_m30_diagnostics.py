"""M30 Diagnostics: Mode 1 vs Mode 2 decoding + Complexity Ladder (1-assoc, 2-fixed-assoc)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m29.multi_assoc_v1 import build_multi_assoc, split_binding_pools

OUT = ROOT / "docs/m30/data"
OUT.mkdir(parents=True, exist_ok=True)


def logits_last(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    return logits[-1]


def softmax_probs(logits):
    m = max(logits)
    exps = [math.exp(x - m) for x in logits]
    s = sum(exps)
    return [x / s for x in exps]


def eval_modes(k, te):
    m1_ok, m1_noncand = 0, 0
    m2_ok, m2_switch_both = 0, 0
    p_corr_sum, p_wrong_sum = 0.0, 0.0

    for ep in te:
        (k_a, v_a), (k_b, v_b) = ep.pairs[0], ep.pairs[1]
        other_k, other_v = (k_b, v_b) if ep.query == k_a else (k_a, v_a)
        wrong_v = other_v

        lg1 = logits_last(k, ep.seq)
        probs1 = softmax_probs(lg1)
        pred1 = max(range(k.V), key=lambda i: lg1[i])
        if pred1 == ep.target:
            m1_ok += 1
        if pred1 not in (v_a, v_b):
            m1_noncand += 1

        # Mode 2: candidate-constrained
        c_pred1 = ep.target if lg1[ep.target] >= lg1[wrong_v] else wrong_v
        if c_pred1 == ep.target:
            m2_ok += 1
        p_corr_sum += probs1[ep.target]
        p_wrong_sum += probs1[wrong_v]

        # Mode 2 query switch
        seq2 = list(ep.seq[:-1]) + [other_k]
        lg2 = logits_last(k, seq2)
        c_pred2 = other_v if lg2[other_v] >= lg2[ep.target] else ep.target
        if c_pred1 == ep.target and c_pred2 == other_v:
            m2_switch_both += 1

    n = len(te)
    return {
        "n": n,
        "mode1_unrestricted_acc": m1_ok / n,
        "mode1_noncandidate_rate": m1_noncand / n,
        "mode2_candidate_acc": m2_ok / n,
        "mode2_query_switch_both": m2_switch_both / n,
        "avg_p_correct": p_corr_sum / n,
        "avg_p_wrong_cand": p_wrong_sum / n,
    }


def main():
    TRAIN_P, HELD_P = split_binding_pools(seed=42)

    # 1. M29 Pilot 2 reproduction + Mode 1 vs Mode 2
    tr2 = build_multi_assoc(3000, 10, TRAIN_P, n_assoc=2, max_dist=2)
    te2_held = build_multi_assoc(400, 777, HELD_P, n_assoc=2, max_dist=2)
    k_p2 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k_p2, seed=1)
    r_p2 = train_episodes(k_p2, tr2, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    modes = eval_modes(k_p2, te2_held)
    modes["train_loss"] = r_p2["history"][-1]["train_loss"]
    print("MODE_AUDIT:", modes, flush=True)

    # 2. Complexity Ladder Exp 1: n_assoc=1 (16 keys, 16 values, held-out bindings)
    tr1 = build_multi_assoc(3000, 10, TRAIN_P, n_assoc=1, max_dist=2)
    te1_held = build_multi_assoc(400, 777, HELD_P, n_assoc=1, max_dist=2)
    k1 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k1, seed=1)
    r1 = train_episodes(k1, tr1, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    exp1 = {
        "n_assoc": 1,
        "train_loss": r1["history"][-1]["train_loss"],
        "heldout_acc": accuracy(k1, te1_held),
        "chance_1_of_16": 1.0 / 16,
    }
    print("EXP1_1ASSOC:", exp1, flush=True)

    # 3. Complexity Ladder Exp 2: 2 fixed bindings {(10,30), (11,31)}, randomized order & query
    fixed_pool = [(10, 30), (11, 31)]
    tr_fix = build_multi_assoc(3000, 10, fixed_pool, n_assoc=2, max_dist=2)
    te_fix = build_multi_assoc(400, 777, fixed_pool, n_assoc=2, max_dist=2)
    k_fix = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k_fix, seed=1)
    r_fix = train_episodes(k_fix, tr_fix, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    exp2 = eval_modes(k_fix, te_fix)
    exp2["train_loss"] = r_fix["history"][-1]["train_loss"]
    print("EXP2_2FIXED:", exp2, flush=True)

    res = {"mode_audit_m29_pilot2": modes, "exp1_one_assoc": exp1, "exp2_two_fixed_assoc": exp2}
    (OUT / "m30_diagnostics.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
