"""M33: Decompose episode-local binding into Task A (copying) and Task B (query-to-key matching)."""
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
from tests.m31.exp_m31_episode_local import KEY_POOL, QUERY_TOK, VAL_POOL, build_episode_local

OUT = ROOT / "docs/m33/data"
OUT.mkdir(parents=True, exist_ok=True)
MATCH_0, MATCH_1 = 100, 101


def build_task_a(n: int, seed: int):
    rng = random.Random(seed)
    eps = []
    for _ in range(n):
        k = rng.choice(KEY_POOL)
        v = rng.choice(VAL_POOL)
        eps.append(Episode(seq=[k, v, QUERY_TOK, k], target=v, query=k, pairs=[(k, v)]))
    return eps


def build_task_b(n: int, seed: int, exclude_seqs: set | None = None):
    rng = random.Random(seed)
    eps = []
    seen = set(exclude_seqs) if exclude_seqs else set()
    while len(eps) < n:
        k1, k2 = rng.sample(KEY_POOL, 2)
        v1, v2 = rng.sample(VAL_POOL, 2)
        pairs = [(k1, v1), (k2, v2)]
        rng.shuffle(pairs)
        pos = rng.randint(0, 1)
        qk = pairs[pos][0]
        target = MATCH_0 if pos == 0 else MATCH_1
        seq = (pairs[0][0], pairs[0][1], pairs[1][0], pairs[1][1], QUERY_TOK, qk)
        if seq in seen:
            continue
        seen.add(seq)
        eps.append(Episode(seq=list(seq), target=target, query=qk, pairs=pairs))
    return eps


def logits_last(k, seq):
    out = k.forward(seq, want_logits=True)
    logits = out[1] if isinstance(out, tuple) else out
    return logits[-1]


def main():
    # Task A: Episode-local copying
    trA = build_task_a(3000, 10)
    teA = build_task_a(400, 777)
    kA = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(kA, seed=1)
    rA = train_episodes(kA, trA, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    accA_tr = accuracy(kA, trA)
    accA_te = accuracy(kA, teA)
    print("TASK_A:", {"train_acc": accA_tr, "test_acc": accA_te, "loss": rA["history"][-1]["train_loss"]}, flush=True)

    # Task B: Query-to-key matching (MATCH_0 vs MATCH_1)
    trB = build_task_b(3000, 10)
    trB_seqs = {tuple(e.seq) for e in trB}
    teB = build_task_b(400, 777, exclude_seqs=trB_seqs)
    kB = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(kB, seed=1)
    rB = train_episodes(kB, trB, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    accB_tr = accuracy(kB, trB)
    accB_te = accuracy(kB, teB)

    # Paired query-switch on Task B
    both_ok = 0
    for ep in teB:
        k0, k1 = ep.pairs[0][0], ep.pairs[1][0]
        lg0 = logits_last(kB, ep.seq[:5] + [k0])
        lg1 = logits_last(kB, ep.seq[:5] + [k1])
        p0 = max(range(kB.V), key=lambda i: lg0[i])
        p1 = max(range(kB.V), key=lambda i: lg1[i])
        if p0 == MATCH_0 and p1 == MATCH_1:
            both_ok += 1

    res = {
        "task_a": {"train_acc": accA_tr, "test_acc": accA_te, "loss": rA["history"][-1]["train_loss"]},
        "task_b": {
            "train_acc": accB_tr,
            "test_acc": accB_te,
            "both_correct_switch": both_ok / len(teB),
            "chance": 0.500,
            "loss": rB["history"][-1]["train_loss"],
        },
    }
    print("TASK_B:", res["task_b"], flush=True)
    (OUT / "m33_results.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
