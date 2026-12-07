"""M25 Phase B: graduated learning tasks.

The point of escalating slowly is to find the *smallest* task on which learning breaks, so the
failure can be attributed. Each task below is a superset of the previous one in exactly one
respect.

  T1a  constant answer        the answer never depends on the input at all
  T1b  position-only answer   the answer depends on position, not content
  T1c  copy-last              the answer is the token just before the query (content, no query)
  T2   one-pair association   one key-value pair; the answer is that pair's value
  T3   two-pair retrieval     two pairs, query disambiguates (the M24 task)

T1a is the control that must pass. If it does not, the training pathway is broken and no
conclusion about retrieval is possible. T1c and T2 have identical structure and differ only in
whether the query token has to select among candidates, which is the smallest possible
manipulation of the property under test.
"""
from __future__ import annotations

import random

from tests.m25.retrieval_v2 import SEP, VAL_POOL, KEY_POOL, Episode, check_episode

FILLER = list(range(300, 320))


def t1a_constant(n, seed):
    """Answer is always token 200. No input dependence whatsoever."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        seq = [rng.choice(FILLER) for _ in range(5)] + [SEP]
        out.append(Episode(seq=seq + [rng.choice(FILLER)], target=200, query=seq[-1],
                           pairs=()))
    return out


def t1b_positional(n, seed, vocab=(200, 201, 202)):
    """Answer is the token in slot 0, copied. Content matters, the query does not.

    This isolates 'read a fixed position' from 'use the query'. A model that passes T1b and
    fails T2 has learned to read a position but not to select by content.
    """
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        head = rng.choice(list(vocab))
        seq = [head] + [rng.choice(FILLER) for _ in range(4)] + [SEP]
        out.append(Episode(seq=seq + [rng.choice(FILLER)], target=head,
                           query=seq[-1], pairs=()))
    return out


def t1c_copy_last(n, seed):
    """Answer is the value immediately preceding SEP. No query selection at all."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        vals = rng.sample(VAL_POOL, 2)
        keys = rng.sample(KEY_POOL, 2)
        pairs = list(zip(keys, vals))
        rng.shuffle(pairs)
        seq = [t for p in pairs for t in p] + [SEP]
        # always the value of the LAST pair: a fixed positional rule, still content-dependent
        tgt = pairs[-1][1]
        out.append(Episode(seq=seq + [pairs[-1][0]], target=tgt, query=pairs[-1][0],
                           pairs=tuple(pairs)))
    return out


def t2_one_pair(n, seed, fixed_map=None, key_pool=None, val_pool=None):
    """One key-value pair, then the query. The answer is that value.

    With a single pair the query is redundant, so this tests whether the model can bind a key
    to a value at all. It is deliberately easier than T3: if T2 fails, T3 cannot succeed.
    """
    rng = random.Random(seed)
    kp = key_pool or KEY_POOL[:8]
    vp = val_pool or VAL_POOL[:8]
    out = []
    for _ in range(n):
        k = rng.choice(kp)
        v = fixed_map[k] if fixed_map else rng.choice(vp)
        seq = [k, v, SEP]
        ep = Episode(seq=seq + [k], target=v, query=k, pairs=((k, v),))
        check_episode(ep, 1)
        out.append(ep)
    return out


TASKS = {
    "T1a_constant": t1a_constant,
    "T1b_positional": t1b_positional,
    "T1c_copy_last": t1c_copy_last,
}


def describe():
    return """T1a constant     answer independent of input      control
T1b positional   answer from slot 0                  content, no query
T1c copy_last    answer is the last value            content, no query selection
T2  one_pair     answer is the single pair's value   binding, trivial retrieval
T3  two_pairs    answer is the queried pair's value  the M24 task"""
