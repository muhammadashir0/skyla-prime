"""M25 Phase A: a retrieval benchmark whose invariants are established before use.

M24's benchmark had two defects that made its headline numbers uninterpretable:

  D1  Values were sampled WITH replacement in the first version, so when two pairs shared a
      value, a query-agnostic model was scored correct. It reached 0.625 on a task labelled
      "chance 0.5".

  D2  `ngram_eval` stored context windows of length `order-1` but looked them up at length
      `order`. The longest window was therefore structurally unreachable, every table fell
      back one order, and a reported "order-5" was really order-4. The n-gram bar that M24
      measured the model against was therefore mislabelled.

This module fixes both and, more importantly, *states the properties the task must have* and
checks them. Every episode produced here is asserted to satisfy them; `test_benchmark_
invariants.py` re-checks them from the outside.

Design decisions that matter
----------------------------
* **The key->value map is randomised per episode** (in every split except `memorized`). There
  is consequently no fixed association to memorise: the only way to answer is to locate the
  queried key in the context and read the value beside it. This is what makes "trained on
  random maps, tested on random maps" a genuine relational test rather than a lookup test.

* **Values are distinct within an episode.** This is what makes a fixed slot worth exactly
  1/n_pairs, and it is the property whose absence produced M24's D1.

* **Pairs are shuffled after assignment**, so the identity of the pair occupying any given
  slot is uniform, and no slot predicts the answer.

* **The query is the final token by task format.** That is a property of "predict the next
  token", not a shortcut: the model still has to decide *which* value to place there. The
  answer's *position in the context* varies because the pairs are shuffled. The brief asks for
  randomised query position "where the task format permits" — with a next-token objective it
  does not permit it, and this note is the documentation of that limit.

Random baselines are computed, never assumed. `uniform_chance()` derives 1/n_distinct_values
and `query_independent_baseline()` measures the best query-agnostic strategy empirically.
"""
from __future__ import annotations

import random
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field

SEP = 259
KEY_POOL = list(range(100, 148))      # 48 key symbols
VAL_POOL = list(range(200, 248))      # 48 value symbols

# The task is defined by (n_pairs, distractor_pairs). One task, one difficulty knob at a time.
DEFAULT_PAIRS = 2


@dataclass(frozen=True)
class Episode:
    seq: list[int]
    target: int
    query: int
    pairs: tuple            # ((key, value), ...) in the order they appear
    distractors: tuple = ()

    @property
    def answer(self) -> int:
        return self.target


class InvariantViolation(AssertionError):
    """Raised when a generated episode does not satisfy the task contract."""


def check_episode(ep: Episode, n_pairs: int) -> None:
    """The contract every training or evaluation example must satisfy.

    These are not style checks. Each one corresponds to a way a model could score well
    without doing the task.
    """
    keys = [k for k, _v in ep.pairs]
    vals = [v for _k, v in ep.pairs]
    if len(keys) != n_pairs:
        raise InvariantViolation(f"expected {n_pairs} pairs, got {len(keys)}")
    if len(set(keys)) != len(keys):
        raise InvariantViolation(f"duplicate keys in episode: {keys}")
    if len(set(vals)) != len(vals):
        raise InvariantViolation(f"duplicate values in episode: {vals}")
    if len(set(keys) | {k for k, _v in ep.distractors}) != len(keys) + len(ep.distractors):
        raise InvariantViolation("a key is reused between pairs and distractors")
    all_vals = vals + [v for _k, v in ep.distractors]
    if len(set(all_vals)) != len(all_vals):
        raise InvariantViolation(f"duplicate values across pairs and distractors: {all_vals}")
    if ep.query not in keys:
        raise InvariantViolation(f"query {ep.query} is not a key in the episode")
    matches = [v for k, v in ep.pairs if k == ep.query]
    if len(matches) != 1:
        raise InvariantViolation(f"query has {len(matches)} answers, needs exactly 1")
    if matches[0] != ep.target:
        raise InvariantViolation(f"target {ep.target} is not the queried value {matches[0]}")
    # The sequence must be a well-formed rendering: pairs, then distractors, then SEP, then query.
    body = [t for t in ep.seq[:-1]]
    if body[-1] != SEP:
        raise InvariantViolation("sequence does not place SEP before the query")
    if ep.seq[-1] != ep.query:
        raise InvariantViolation("sequence does not end with the query token")
    expected = [t for k, v in ep.pairs for t in (k, v)]
    expected += [t for k, v in ep.distractors for t in (k, v)] + [SEP]
    if ep.seq[:-1] != expected:
        raise InvariantViolation("sequence body does not match the episode's pairs")


def make_episode(rng: random.Random, key_pool, val_pool, n_pairs=2, n_distractors=0,
                 fixed_map: dict | None = None, query=None,
                 binding_pool: set | None = None) -> Episode:
    """One episode. `fixed_map` forces a memorisable key->value table (split `memorized`).

    `binding_pool`, when given, restricts (key, value) pairs to a declared set. This is what
    makes "unseen bindings" a real property: with pools of 8 keys x 8 values there are only 64
    bindings, so a few hundred training episodes cover essentially all of them and a test set
    drawn from the same pools is NOT testing novel associations. The held-out split therefore
    declares which bindings are withheld and draws only from those.
    """
    if binding_pool is not None:
        keys = rng.sample(sorted({k for k, _v in binding_pool}), min(n_pairs, len(binding_pool)))
        for _ in range(500):
            vals, seen_k, ok = [], set(), True
            for kk in keys:
                cand = [v for (a, v) in binding_pool if a == kk and v not in vals]
                if not cand:
                    ok = False
                    break
                vals.append(rng.choice(cand))
            if ok and len(set(vals)) == len(vals):
                pairs = list(zip(keys, vals))
                break
        else:
            raise InvariantViolation("cannot draw distinct pairs from the binding pool")
        rng.shuffle(pairs)
        q = query if query is not None else pairs[rng.randrange(n_pairs)][0]
        tgt = dict(pairs)[q]
        body = [t for k, v in pairs for t in (k, v)] + [SEP]
        ep = Episode(seq=body + [q], target=tgt, query=q, pairs=tuple(pairs))
        check_episode(ep, n_pairs)
        return ep

    keys = rng.sample(list(key_pool), n_pairs)
    if fixed_map is not None:
        vals = [fixed_map[k] for k in keys]
        if len(set(vals)) != len(vals):
            # A fixed map can collide; resample keys until the episode is valid. Documented
            # rather than silently accepted, because duplicate values break the task.
            for _ in range(200):
                keys = rng.sample(list(key_pool), n_pairs)
                vals = [fixed_map[k] for k in keys]
                if len(set(vals)) == len(vals):
                    break
            else:
                raise InvariantViolation("fixed map cannot produce distinct values")
    else:
        vals = rng.sample(list(val_pool), n_pairs)
    pairs = list(zip(keys, vals))
    rng.shuffle(pairs)

    dist = []
    if n_distractors:
        dkeys = [k for k in val_pool if k not in keys][:0]  # placeholder, replaced below
        dkeys = [k for k in KEY_POOL if k not in keys]
        dkeys = rng.sample(dkeys, n_distractors)
        used = {v for v in vals}
        dvals = rng.sample([v for v in VAL_POOL if v not in used], n_distractors)
        dist = list(zip(dkeys, dvals))
        pairs = pairs + dist if rng.random() < 0.5 else dist + pairs
        dbody = [(k, v) for k, v in dist]
    else:
        dbody = []

    q = query if query is not None else pairs[rng.randrange(n_pairs)][0]
    tgt = dict(pairs)[q]
    # Rebuild in true rendered order, separating the real pairs from any distractors so the
    # contract check can verify which entries carry the binding.
    body = [t for k, v in pairs for t in (k, v)] + [SEP]
    real = tuple(p for p in pairs if p[0] in keys)
    ep = Episode(seq=body + [q], target=tgt, query=q, pairs=real,
                 distractors=tuple(p for p in pairs if p[0] not in keys))
    check_episode(ep, n_pairs)
    return ep


def build(split: str, n: int, seed: int, n_pairs=2, n_distractors=0, **kw) -> list[Episode]:
    """Deterministic episodes from (split, seed). Same seed => byte-identical episodes."""
    # M26 DEFECT FIX: this was `hash(split)`, and Python string hashing is randomised per
    # process (PYTHONHASHSEED), so every run produced DIFFERENT episodes for the same
    # (split, seed). Fingerprints were not reproducible across processes, two experiments
    # nominally sharing a test set did not share one, and `test_generation_is_reproducible`
    # passed only because it compared two calls inside the SAME process.
    rng = random.Random((zlib.crc32(split.encode()) & 0xFFFF) ^ seed)
    fixed_map = kw.pop("fixed_map", None)
    binding_pool = kw.pop("binding_pool", None)
    kp = kw.pop("key_pool", KEY_POOL)      # popped ONCE: popping inside the comprehension
    vp = kw.pop("val_pool", VAL_POOL)      # reverted to the full pools after one episode
    return [make_episode(rng, kp, vp, n_pairs, n_distractors, fixed_map,
                         binding_pool=binding_pool)
            for _ in range(n)]


# --------------------------------------------------------------------------- splits
def split_plan(n_pairs=2, n_train_keys=8, n_train_vals=8, n_holdout_bindings=16):
    """Define every split explicitly, so what is held out is unambiguous.

    memorized        fixed key->value map over TRAIN_KEY x TRAIN_VAL, used for train and test
    A_novel          **PRIMARY**. Every key and every value is familiar, but the (key, value)
                     BINDINGS evaluated on are withheld from training. The pools are small
                     enough that a random map would cover almost every binding, so the withheld
                     set is declared explicitly rather than left to chance.
    B_unseen_keys    test keys never appear in training; values familiar. Diagnostic only.
    C_unseen_vals    test values never appear in training; keys familiar. Diagnostic only: a
                     learned output layer cannot generate an unseen token, so failure here is
                     expected and is NOT evidence about relational learning.
    D_permutation    the memorised map with new orderings and query choices
    """
    tkeys = KEY_POOL[:n_train_keys]
    tvals = VAL_POOL[:n_train_vals]
    fixed = dict(zip(tkeys, tvals))
    all_bindings = [(k, v) for k in tkeys for v in tvals]
    # Deterministic split of the 64 possible bindings, spread so that EVERY key and EVERY
    # value still occurs in training (that is what makes them "familiar symbols"). An earlier
    # version took every 4th binding in row-major order, which put both withheld values on
    # two keys only — a holdout that tested a fraction of the vocabulary.
    heldout = set()
    for i in range(len(tkeys)):
        for off in (0, 1):
            heldout.add((tkeys[i], tvals[(i * 3 + off) % len(tvals)]))
    train_bindings = [b for b in all_bindings if b not in heldout]
    return {
        "memorized": dict(key_pool=tkeys, val_pool=tvals, fixed_map=fixed),
        "A_novel": dict(key_pool=tkeys, val_pool=tvals, fixed_map=None,
                        binding_pool=heldout),
        "A_novel_train": dict(key_pool=tkeys, val_pool=tvals, fixed_map=None,
                              binding_pool=set(train_bindings)),
        "B_unseen_keys": dict(key_pool=KEY_POOL[n_train_keys:n_train_keys * 2],
                              val_pool=tvals, fixed_map=None),
        "C_unseen_vals": dict(key_pool=tkeys,
                              val_pool=VAL_POOL[n_train_vals:n_train_vals * 2],
                              fixed_map=None),
        "D_permutation": dict(key_pool=tkeys, val_pool=tvals, fixed_map=fixed),
    }, n_pairs


def heldout_binding_report():
    """Which bindings are withheld, for the report. Never derived by guesswork."""
    tkeys, tvals = KEY_POOL[:8], VAL_POOL[:8]
    allb = [(k, v) for k in tkeys for v in tvals]
    held = {(tkeys[i], tvals[(i * 3 + off) % len(tvals)])
            for i in range(len(tkeys)) for off in (0, 1)}
    return {"n_total_bindings": len(allb), "n_heldout": len(held),
            "n_train_bindings": len(allb) - len(held),
            "keys_in_holdout": len({k for k, _v in held}),
            "values_in_holdout": len({v for _k, v in held}),
            "heldout": sorted(held)}


def fingerprint(episodes) -> str:
    """Stable digest of a split, so leakage between splits is checkable."""
    import hashlib
    h = hashlib.sha256()
    for ep in episodes:
        h.update((",".join(map(str, ep.seq)) + f"|{ep.target}\n").encode())
    return h.hexdigest()[:16]


# ------------------------------------------------------------------------ baselines
def uniform_chance(episodes) -> float:
    """Theoretical random baseline: 1 / (number of distinct values that could be the answer).

    For n_pairs distinct values this is 1/n_pairs. NEVER assume 0.5.
    """
    return sum(1.0 / len(ep.pairs) for ep in episodes) / len(episodes)


def query_independent_baseline(episodes, strategy="first") -> float:
    """Best query-agnostic guessing. `strategy` picks a fixed rule over the context.

    These are the shortcuts that must NOT pass. Each ignores the query entirely.
    """
    ok = 0
    for ep in episodes:
        body = ep.seq[:-1]
        vals = [body[i] for i in range(1, len(body), 2) if i < len(body)]
        vals = [v for v in vals if v != SEP and v in VAL_POOL] or [body[1]]
        if strategy == "first":
            pred = vals[0]
        elif strategy == "last":
            pred = vals[-1]
        elif strategy == "mode":
            pred = Counter(vals).most_common(1)[0][0]
        elif strategy == "second":
            pred = vals[1] if len(vals) > 1 else vals[0]
        else:
            raise ValueError(strategy)
        ok += pred == ep.target
    return ok / len(episodes)


def all_query_independent(episodes) -> dict:
    out = {s: query_independent_baseline(episodes, s) for s in ("first", "last", "mode", "second")}
    out["uniform"] = uniform_chance(episodes)
    out["best"] = max(out.values())
    return out


def ngram_baseline(train, test, order) -> float:
    """Correct order-k n-gram: store and look up the SAME window length.

    M24's version stored `order-1` and looked up `order`, which silently demoted every
    reported order. This is the fixed implementation, and `test_ngram_order_is_honest`
    checks that a higher order is never reported for a weaker context.
    """
    table = defaultdict(Counter)
    for ep in train:
        full = ep.seq + [ep.target]
        for i in range(len(full)):
            # order context tokens, i.e. full[i-order:i]. M24 used i-order+1, which stores
            # one token fewer than it looks up: the longest stored window is unreachable and
            # every table silently falls back an order. This is the corrected indexing.
            table[tuple(full[max(0, i - order):i])][full[i]] += 1
    ok = 0
    for ep in test:
        pred = None
        for m in range(min(order, len(ep.seq)), 0, -1):
            c = table.get(tuple(ep.seq[-m:]))
            if c:
                pred = max(c, key=lambda z: c[z])
                break
        if pred is None:
            pred = max(table[()], key=lambda z: table[()][z])
        ok += pred == ep.target
    return ok / len(test)


# ------------------------------------------------------------------- counterfactuals
def counterfactuals(ep: Episode):
    """Every query choice for the same context: (query, correct answer) pairs.

    Used to establish that the expected answer CHANGES with the query, which is what makes a
    query-independent predictor systematically wrong rather than merely unlucky.
    """
    body = ep.seq[:-1]
    return [(k, v) for k, v in ep.pairs]
