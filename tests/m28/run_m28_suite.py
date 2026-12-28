"""M28 Comprehensive Evaluation Suite on M27 Task3_short_induction (seed=1, 4000 steps)."""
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
from tests.m26.tasks_v1 import (
    best_absolute_slot,
    copy_first_baseline,
    copy_last_baseline,
    m25_binding_pools,
    mode_baseline,
    ngram_baseline,
    task_c,
    task_d,
)

OUT = ROOT / "docs/m28/data"
OUT.mkdir(parents=True, exist_ok=True)


def argmax_pred(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    last = logits[-1]
    return max(range(k.V), key=lambda i: last[i])


def eval_with_baselines(k, tr, te, name):
    acc = accuracy(k, te)
    slot, slot_acc = best_absolute_slot(te)
    return {
        "name": name,
        "n": len(te),
        "model_acc": acc,
        "best_fixed_slot": {"slot": slot, "acc": slot_acc},
        "copy_first": copy_first_baseline(te),
        "copy_last": copy_last_baseline(te),
        "mode": mode_baseline(tr, te),
        "ngram5": ngram_baseline(tr, te, 5),
    }


def main():
    # 1. Reproduce M27 Task3_short_induction (seed=1, 4000 steps)
    tr = task_c(3000, 10, n_sym=8, max_prefix=2, max_gap=2)
    te_ref = task_c(400, 777, n_sym=8, max_prefix=2, max_gap=2)

    ckpt_path = OUT / "task3_seed1_ckpt.json"
    k = NativeKernel(512, 64, 2, 24)
    if ckpt_path.exists():
        ckpt = json.loads(ckpt_path.read_text())
        for i, v in enumerate(ckpt["params"]):
            k.params[i] = v
        train_loss, secs = 0.0005003297958312816, 0.0
    else:
        init_kernel_weights(k, seed=1)
        r = train_episodes(k, tr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
        train_loss, secs = r["history"][-1]["train_loss"], round(r["seconds"], 1)
        ckpt = {"d": 64, "L": 2, "T": 24, "V": 512, "seed": 1, "steps": 4000, "params": list(k.params)}
        ckpt_path.write_text(json.dumps(ckpt))

    repro = eval_with_baselines(k, tr, te_ref, "Ref_M27_Task3")
    repro["train_loss"] = train_loss
    repro["secs"] = secs
    print("REPRO:", repro, flush=True)

    # 2. Generalization ladder (no retraining)
    ladder = [repro]
    ladder.append(eval_with_baselines(k, tr, task_c(400, 777, n_sym=8, max_prefix=4, max_gap=1), "Test1_rand_pos"))
    ladder.append(eval_with_baselines(k, tr, task_c(400, 777, n_sym=8, max_prefix=1, max_gap=4), "Test2_long_gap"))
    ladder.append(eval_with_baselines(k, tr, task_c(400, 777, n_sym=16, max_prefix=6, max_gap=6), "Test3_long_seq"))

    # Test 4: Unseen (A, B) combinations
    train_pairs = set()
    for ep in tr:
        a = ep.seq[-1]
        b = ep.seq[ep.seq.index(a) + 1]
        train_pairs.add((a, b))
    te_all = task_c(2000, 777, n_sym=8, max_prefix=2, max_gap=2)
    te_unseen = [ep for ep in te_all if (ep.seq[-1], ep.target) not in train_pairs][:400]
    if te_unseen:
        ladder.append(eval_with_baselines(k, tr, te_unseen, "Test4_unseen_AB"))
    else:
        ladder.append({"name": "Test4_unseen_AB", "n": 0, "note": "all 56 (A,B) pairs covered in 3000 train eps"})

    # Test 5: Symbol-role remapping (shift sym IDs +20 -> [30..37])
    te_remap = [Episode(seq=[x + 20 for x in ep.seq], target=ep.target + 20, query=ep.seq[-1] + 20, pairs=[]) for ep in te_ref]
    ladder.append(eval_with_baselines(k, tr, te_remap, "Test5_remap_ids"))

    # Test 6: Full Task C
    ladder.append(eval_with_baselines(k, tr, task_c(400, 777), "Test6_full_TaskC"))

    # Test 7: M25 Task D held-out bindings
    HELD, _ = m25_binding_pools()
    ladder.append(eval_with_baselines(k, tr, task_d(400, 777, binding_pool=HELD), "Test7_M25_TaskD"))

    for row in ladder[1:]:
        print("LADDER:", row["name"], "acc=", row.get("model_acc"), "slot=", row.get("best_fixed_slot"), flush=True)

    # 3. Stronger causal counterfactuals (n=400)
    cf1_changed, cf1_to_c, cf1_stayed_b = 0, 0, 0
    for ep in te_ref:
        seq = list(ep.seq)
        a = seq[-1]
        idx_b = seq.index(a) + 1
        b = seq[idx_b]
        c = b + 1 if b + 1 < 18 else b - 1
        seq_c = list(seq)
        seq_c[idx_b] = c
        pred = argmax_pred(k, seq_c)
        if pred != b:
            cf1_changed += 1
        if pred == c:
            cf1_to_c += 1
        if pred == b:
            cf1_stayed_b += 1

    # CF2: two-pattern query tracking: [A, B, C, D, A] -> B, change query A->C -> D
    rng = random.Random(777)
    cf2_base_ok, cf2_track_ok = 0, 0
    for _ in range(400):
        a, b, c, d = rng.sample(range(10, 18), 4)
        if argmax_pred(k, [a, b, c, d, a]) == b:
            cf2_base_ok += 1
        if argmax_pred(k, [a, b, c, d, c]) == d:
            cf2_track_ok += 1

    # CF3: irrelevant distractor insertion before A B ... A
    cf3_ok = 0
    for ep in te_ref:
        seq = list(ep.seq)
        # insert a symbol not equal to A or B at index 0
        dist = next(x for x in range(10, 18) if x != seq[-1] and x != ep.target)
        if argmax_pred(k, [dist] + seq) == ep.target:
            cf3_ok += 1

    cf = {
        "CF1_earlier_cont": {
            "n": len(te_ref),
            "changed_rate": cf1_changed / len(te_ref),
            "tracked_to_C_rate": cf1_to_c / len(te_ref),
            "stayed_at_B_rate": cf1_stayed_b / len(te_ref),
        },
        "CF2_two_pattern_query": {
            "n": 400,
            "query_A_to_B": cf2_base_ok / 400,
            "query_C_to_D": cf2_track_ok / 400,
        },
        "CF3_distractor_prepend": {
            "n": len(te_ref),
            "acc_preserved": cf3_ok / len(te_ref),
        },
    }
    print("CF:", cf, flush=True)

    res = {"ladder": ladder, "counterfactuals": cf}
    (OUT / "m28_results.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
