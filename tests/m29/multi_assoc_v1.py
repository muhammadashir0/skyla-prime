"""M29 Phase B: Multi-association retrieval benchmark with disjoint (K, V) binding splits."""
from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.m25.retrieval_v2 import Episode

KEY_POOL = list(range(10, 26))   # 16 keys
VAL_POOL = list(range(30, 46))   # 16 values
DIST_POOL = list(range(50, 66))  # 16 distractors
QUERY_TOK = 4


def split_binding_pools(seed: int = 42):
    """Split 16x16=256 (K,V) pairs into 192 train and 64 held-out, ensuring every K and V is in train."""
    all_pairs = [(k, v) for k in KEY_POOL for v in VAL_POOL]
    rng = random.Random(seed)
    rng.shuffle(all_pairs)
    held = set(all_pairs[:64])
    train = [p for p in all_pairs if p not in held]
    # Verify every key and value appears in train
    assert len({k for k, _ in train}) == len(KEY_POOL)
    assert len({v for _, v in train}) == len(VAL_POOL)
    return train, list(held)


def build_multi_assoc(n: int, seed: int, binding_pool: list[tuple[int, int]], n_assoc: int = 2, max_dist: int = 2):
    rng = random.Random(seed)
    eps = []
    for _ in range(n):
        # Sample n_assoc pairs with unique keys and unique values
        chosen = []
        used_k, used_v = set(), set()
        while len(chosen) < n_assoc:
            k, v = rng.choice(binding_pool)
            if k not in used_k and v not in used_v:
                chosen.append((k, v))
                used_k.add(k)
                used_v.add(v)
        # Build sequence with optional prefix/interleaving distractors
        seq = []
        n_pre = rng.randint(0, max_dist)
        seq.extend(rng.sample(DIST_POOL, n_pre))
        for k, v in chosen:
            seq.extend([k, v])
            if max_dist > 0 and rng.random() < 0.5:
                seq.append(rng.choice(DIST_POOL))
        qk, qv = rng.choice(chosen)
        seq.extend([QUERY_TOK, qk])
        eps.append(Episode(seq=seq, target=qv, query=qk, pairs=chosen))
    return eps


def fingerprint(eps: list[Episode]) -> str:
    h = hashlib.sha256()
    for e in eps:
        h.update(json.dumps([e.seq, e.target]).encode())
    return h.hexdigest()[:16]
