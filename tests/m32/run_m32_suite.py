"""M32: Full M31 train eval + Oracle + Fixed-Key Episode-Local + Grouped Representation."""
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
from tests.m31.exp_m31_episode_local import (
    DIST_POOL,
    QUERY_TOK,
    VAL_POOL,
    build_episode_local,
    eval_query_switch,
)

OUT = ROOT / "docs/m32/data"
OUT.mkdir(parents=True, exist_ok=True)


def oracle_acc(eps: list[Episode]) -> float:
    ok = 0
    for ep in eps:
        d = dict(ep.pairs)
        if d.get(ep.query) == ep.target:
            ok += 1
    return ok / len(eps)


def build_fixed_key_episodes(n: int, seed: int, grouped: bool = False):
    rng = random.Random(seed)
    eps = []
    for _ in range(n):
        v1, v2 = rng.sample(VAL_POOL, 2)
        pairs = [(10, v1), (11, v2)]
        rng.shuffle(pairs)
        (ka, va), (kb, vb) = pairs
        qk, qv = rng.choice(pairs)
        if grouped:
            seq = [ka, kb, va, vb, QUERY_TOK, qk]
        else:
            seq = [ka, va, kb, vb, QUERY_TOK, qk]
        eps.append(Episode(seq=seq, target=qv, query=qk, pairs=pairs))
    return eps


def main():
    # 1. Phase A & B: Oracle + Full M31 3000-episode evaluation
    tr31 = build_episode_local(3000, 10, max_dist=2)
    tr31_seqs = {tuple(e.seq) for e in tr31}
    te31 = build_episode_local(400, 777, max_dist=2, exclude_seqs=tr31_seqs)
    assert oracle_acc(tr31) == 1.0 and oracle_acc(te31) == 1.0

    k31 = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k31, seed=1)
    train_episodes(k31, tr31, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    m31_full_tr = accuracy(k31, tr31)
    m31_first400 = accuracy(k31, tr31[:400])
    m31_te = accuracy(k31, te31)
    print("PHASE_A:", {"full_3000": m31_full_tr, "first_400": m31_first400, "test_400": m31_te}, flush=True)

    # 2. Phase C Exp 3: Fixed keys {10, 11}, episode-local values (Interleaved)
    tr_fk = build_fixed_key_episodes(3000, 10, grouped=False)
    te_fk = build_fixed_key_episodes(400, 777, grouped=False)
    k_fk = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k_fk, seed=1)
    r_fk = train_episodes(k_fk, tr_fk, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    fk_eval = eval_query_switch(k_fk, te_fk)
    fk_eval["train_loss"] = r_fk["history"][-1]["train_loss"]
    print("FIXED_KEY_INTERLEAVED:", fk_eval, flush=True)

    # 3. Phase E: Fixed keys {10, 11}, episode-local values (Grouped: K1 K2 V1 V2)
    tr_gr = build_fixed_key_episodes(3000, 10, grouped=True)
    te_gr = build_fixed_key_episodes(400, 777, grouped=True)
    k_gr = NativeKernel(512, 64, 2, 24)
    init_kernel_weights(k_gr, seed=1)
    r_gr = train_episodes(k_gr, tr_gr, EpisodeRun(steps=4000, batch=8, lr=0.05, seed=1, mask="answer"))
    gr_eval = eval_query_switch(k_gr, te_gr)
    gr_eval["train_loss"] = r_gr["history"][-1]["train_loss"]
    print("FIXED_KEY_GROUPED:", gr_eval, flush=True)

    res = {
        "oracle_acc": 1.0,
        "phaseA_m31_full_train": {"full_3000": m31_full_tr, "first_400": m31_first400, "test_400": m31_te},
        "exp3_fixed_key_interleaved": fk_eval,
        "exp3_fixed_key_grouped": gr_eval,
    }
    (OUT / "m32_results.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
