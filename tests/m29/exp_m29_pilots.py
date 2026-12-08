"""M29 Pilots 1 & 2: Multi-association memorization and randomized 2-association training."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import EpisodeRun, accuracy, train_episodes
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m26.tasks_v1 import (
    best_absolute_slot,
    copy_first_baseline,
    copy_last_baseline,
    mode_baseline,
    ngram_baseline,
)
from tests.m29.multi_assoc_v1 import build_multi_assoc, fingerprint, split_binding_pools

OUT = ROOT / "docs/m29/data"
OUT.mkdir(parents=True, exist_ok=True)


def argmax_pred(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    last = logits[-1]
    return max(range(k.V), key=lambda i: last[i])


def main():
    TRAIN_P, HELD_P = split_binding_pools(seed=42)
    tr = build_multi_assoc(3000, 10, TRAIN_P, n_assoc=2, max_dist=2)
    te_seen = build_multi_assoc(400, 777, TRAIN_P, n_assoc=2, max_dist=2)
    te_held = build_multi_assoc(400, 777, HELD_P, n_assoc=2, max_dist=2)

    slot, slot_acc = best_absolute_slot(te_held)
    baselines = {
        "fp_train": fingerprint(tr),
        "fp_held": fingerprint(te_held),
        "uniform_over_2_in_ctx": 0.500,
        "uniform_over_16_vals": 1.0 / 16,
        "best_fixed_slot": {"slot": slot, "acc": slot_acc},
        "copy_first": copy_first_baseline(te_held),
        "copy_last": copy_last_baseline(te_held),
        "mode": mode_baseline(tr, te_held),
        "ngram5": ngram_baseline(tr, te_held, 5),
    }
    print("BASELINES:", baselines, flush=True)

    # Pilot 1: Memorization (n_train=8)
    tr8 = tr[:8]
    k1 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k1, seed=1)
    r1 = train_episodes(k1, tr8, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    pilot1 = {
        "n_train": 8,
        "steps": 4000,
        "train_loss": r1["history"][-1]["train_loss"],
        "train_acc": accuracy(k1, tr8),
        "heldout_acc": accuracy(k1, te_held),
        "secs": round(r1["seconds"], 1),
    }
    print("PILOT1:", pilot1, flush=True)

    # Pilot 2: Randomized 2-association training (n_train=3000)
    k2 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k2, seed=1)
    r2 = train_episodes(k2, tr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))

    # Paired query-switching counterfactuals on te_held
    orig_ok, new_ok, both_ok = 0, 0, 0
    for ep in te_held:
        (k_a, v_a), (k_b, v_b) = ep.pairs[0], ep.pairs[1]
        other_k, other_v = (k_b, v_b) if ep.query == k_a else (k_a, v_a)
        p1 = argmax_pred(k2, ep.seq)
        seq2 = list(ep.seq[:-1]) + [other_k]
        p2 = argmax_pred(k2, seq2)
        if p1 == ep.target:
            orig_ok += 1
        if p2 == other_v:
            new_ok += 1
        if p1 == ep.target and p2 == other_v:
            both_ok += 1

    pilot2 = {
        "n_train": 3000,
        "steps": 4000,
        "train_loss": r2["history"][-1]["train_loss"],
        "seen_acc": accuracy(k2, te_seen),
        "held_acc": accuracy(k2, te_held),
        "cf_query_switch": {
            "n": len(te_held),
            "orig_acc": orig_ok / len(te_held),
            "new_acc": new_ok / len(te_held),
            "both_correct_tracking": both_ok / len(te_held),
        },
        "secs": round(r2["seconds"], 1),
    }
    print("PILOT2:", pilot2, flush=True)

    res = {"baselines": baselines, "pilot1_memorize": pilot1, "pilot2_randomized": pilot2}
    (OUT / "m29_pilots.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
