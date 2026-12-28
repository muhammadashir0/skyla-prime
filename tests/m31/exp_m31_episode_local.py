"""M31: Episode-local 2-association binding retrieval (no persistent global table)."""
from __future__ import annotations

import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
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
    mode_baseline,
    ngram_baseline,
)

OUT = ROOT / "docs/m31/data"
OUT.mkdir(parents=True, exist_ok=True)

KEY_POOL = list(range(10, 26))   # 16 keys
VAL_POOL = list(range(30, 46))   # 16 values
DIST_POOL = list(range(50, 66))  # 16 distractors
QUERY_TOK = 4


def build_episode_local(n: int, seed: int, max_dist: int = 2, exclude_seqs: set | None = None):
    rng = random.Random(seed)
    eps = []
    seen = set(exclude_seqs) if exclude_seqs else set()
    while len(eps) < n:
        k1, k2 = rng.sample(KEY_POOL, 2)
        v1, v2 = rng.sample(VAL_POOL, 2)
        pairs = [(k1, v1), (k2, v2)]
        rng.shuffle(pairs)
        seq = rng.sample(DIST_POOL, rng.randint(0, max_dist))
        for k, v in pairs:
            seq.extend([k, v])
            if max_dist > 0 and rng.random() < 0.5:
                seq.append(rng.choice(DIST_POOL))
        qk, qv = rng.choice(pairs)
        full_seq = tuple(seq + [QUERY_TOK, qk])
        if full_seq in seen:
            continue
        seen.add(full_seq)
        eps.append(Episode(seq=list(full_seq), target=qv, query=qk, pairs=pairs))
    return eps


def global_map_baseline(tr: list[Episode], te: list[Episode]) -> float:
    counts = defaultdict(Counter)
    for ep in tr:
        for k, v in ep.pairs:
            counts[k][v] += 1
    best_v = {k: c.most_common(1)[0][0] for k, c in counts.items()}
    return sum(1 for ep in te if best_v.get(ep.query) == ep.target) / len(te)


def logits_last(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    return logits[-1]


def eval_query_switch(k, eps: list[Episode]):
    m1_ok, m2_ok, m1_both, m2_both = 0, 0, 0, 0
    for ep in eps:
        (k_a, v_a), (k_b, v_b) = ep.pairs[0], ep.pairs[1]
        other_k, other_v = (k_b, v_b) if ep.query == k_a else (k_a, v_a)

        lg1 = logits_last(k, ep.seq)
        p1 = max(range(k.V), key=lambda i: lg1[i])
        c1 = ep.target if lg1[ep.target] >= lg1[other_v] else other_v

        seq2 = list(ep.seq[:-1]) + [other_k]
        lg2 = logits_last(k, seq2)
        p2 = max(range(k.V), key=lambda i: lg2[i])
        c2 = other_v if lg2[other_v] >= lg2[ep.target] else ep.target

        if p1 == ep.target:
            m1_ok += 1
        if c1 == ep.target:
            m2_ok += 1
        if p1 == ep.target and p2 == other_v:
            m1_both += 1
        if c1 == ep.target and c2 == other_v:
            m2_both += 1

    n = len(eps)
    return {
        "n": n,
        "mode1_acc": m1_ok / n,
        "mode2_cand_acc": m2_ok / n,
        "mode1_both_correct_switch": m1_both / n,
        "mode2_both_correct_switch": m2_both / n,
    }


def main():
    tr = build_episode_local(3000, 10, max_dist=2)
    tr_seqs = {tuple(e.seq) for e in tr}
    te = build_episode_local(400, 777, max_dist=2, exclude_seqs=tr_seqs)

    slot, slot_acc = best_absolute_slot(te)
    baselines = {
        "n_train": len(tr),
        "n_test": len(te),
        "overlap": len(tr_seqs & {tuple(e.seq) for e in te}),
        "global_map_baseline": global_map_baseline(tr, te),
        "best_fixed_slot": {"slot": slot, "acc": slot_acc},
        "copy_first": copy_first_baseline(te),
        "copy_last": copy_last_baseline(te),
        "mode": mode_baseline(tr, te),
        "ngram5": ngram_baseline(tr, te, 5),
        "uniform_2_cand": 0.500,
        "uniform_16_val": 1.0 / 16,
    }
    print("BASELINES:", baselines, flush=True)

    k = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k, seed=1)
    r = train_episodes(k, tr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))

    train_eval = eval_query_switch(k, tr[:400])
    test_eval = eval_query_switch(k, te)

    res = {
        "baselines": baselines,
        "train_loss": r["history"][-1]["train_loss"],
        "secs": round(r["seconds"], 1),
        "train_eval": train_eval,
        "test_eval": test_eval,
    }
    print("TRAIN_EVAL:", train_eval, flush=True)
    print("TEST_EVAL:", test_eval, flush=True)
    (OUT / "m31_results.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
