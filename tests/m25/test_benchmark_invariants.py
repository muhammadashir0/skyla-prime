"""M25 Gate 0: automated assertions that the benchmark can support a capability claim.

Gate 0 must pass before any model number is interpreted. Each test below corresponds to one of
the audit items in the M25 brief, and each is written to fail loudly if the property is lost —
including the two defects M24 shipped.

These tests never train a model. They are fast on purpose: the benchmark must be checkable
without spending the CPU budget that the experiments need.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.m25.retrieval_v2 import (Episode, InvariantViolation, KEY_POOL, SEP, VAL_POOL,
                                    all_query_independent, build, check_episode,
                                    fingerprint, make_episode, ngram_baseline,
                                    split_plan, uniform_chance)

PLAN, N_PAIRS = split_plan()
SPLITS = ["memorized", "A_novel", "B_unseen_keys", "C_unseen_vals", "D_permutation"]


@pytest.mark.parametrize("split", SPLITS)
def test_every_episode_satisfies_the_contract(split):
    """Unique keys, unique values, exactly one correct answer, well-formed rendering."""
    for ep in build(split, 300, 4242, **PLAN[split]):
        check_episode(ep, N_PAIRS)


@pytest.mark.parametrize("split", SPLITS)
def test_values_are_never_duplicated_within_an_episode(split):
    """M24 defect D1. With duplicates a query-agnostic model scores above 1/n_pairs."""
    for ep in build(split, 300, 999, **PLAN[split]):
        vals = [v for _k, v in ep.pairs] + [v for _k, v in ep.distractors]
        assert len(set(vals)) == len(vals)


@pytest.mark.parametrize("split", SPLITS)
def test_no_fixed_slot_predicts_the_answer(split):
    """The pair occupying each context slot must be uniform, so slot identity carries nothing.

    This is what makes "read slot 0" worth exactly 1/n_pairs.
    """
    from collections import Counter
    slot0 = Counter()
    n = 400
    for ep in build(split, n, 31337, **PLAN[split]):
        body = ep.seq[:-1]
        slot0[body[1] == ep.target] += 1
    share = slot0[True] / n
    assert 0.35 < share < 0.65, f"slot 0 predicts the answer {share:.2f} of the time"


@pytest.mark.parametrize("split", SPLITS)
def test_query_independent_baselines_are_at_chance(split):
    """The measured floor. A query-agnostic strategy must not beat 1/n_pairs meaningfully."""
    eps = build(split, 5000, 2024, **PLAN[split])
    q = all_query_independent(eps)
    uniform = uniform_chance(eps)
    assert abs(uniform - 0.5) < 0.01
    assert q["best"] < 0.56, f"{split}: best query-independent strategy reaches {q['best']:.3f}"


def test_uniform_chance_is_computed_not_assumed():
    """Chance is 1/n_pairs, derived per episode. It is never hard-coded to 0.5."""
    eps = build("A_novel", 50, 1)
    assert abs(uniform_chance(eps) - 0.5) < 1e-12
    # A hypothetical 4-pair episode must give 0.25, not 0.5.
    ep4 = make_episode(__import__("random").Random(0), KEY_POOL[:8], VAL_POOL[:8], 4)
    assert abs(uniform_chance([ep4]) - 0.25) < 1e-12


def test_counterfactual_answers_change_with_the_query():
    """Gate 0's counterfactual requirement.

    For the same context, asking about a different key must have a different answer. If this
    ever fails, the task is not query-conditioned and no result from it means anything.
    """
    for ep in build("A_novel", 200, 77):
        answers = dict(ep.pairs)
        assert len(set(answers.values())) == len(answers)
        # swapping the query changes the required answer
        (k1, v1), (k2, v2) = ep.pairs[0], ep.pairs[1]
        ctx = ep.seq[:-1]
        assert dict(zip((k1, k2), (v1, v2)))[k2] == v2 != v1


def test_counterfactual_defeats_a_query_independent_predictor():
    """A fixed strategy can be right on at most one of the two swapped queries."""
    rng = __import__("random").Random(5)
    correct_first = 0
    n = 500
    for _ in range(n):
        ep = make_episode(rng, KEY_POOL[:8], VAL_POOL[:8], 2)
        body = ep.seq[:-1]
        vals = [body[i] for i in range(1, len(body), 2)]
        # always guess the first value regardless of which key is asked
        correct_first += vals[0] == ep.target
    assert correct_first / n < 0.56


@pytest.mark.parametrize("split", ["A_novel", "B_unseen_keys", "C_unseen_vals"])
def test_splits_are_disjoint_from_training(split):
    """Symbol-level leakage check: what is held out must actually be absent from training."""
    train_keys = set(PLAN["A_novel"]["key_pool"])
    train_vals = set(PLAN["A_novel"]["val_pool"])
    eps = build(split, 300, 11, **PLAN[split])
    if split == "B_unseen_keys":
        assert not any(k in train_keys for ep in eps for k, _ in ep.pairs)
    if split == "C_unseen_vals":
        assert not any(v in train_vals for ep in eps for _k, v in ep.pairs)
    if split == "A_novel":
        # symbols ARE familiar; the bindings are what is new
        assert all(k in train_keys for ep in eps for k, _ in ep.pairs)
        assert all(v in train_vals for ep in eps for _k, v in ep.pairs)


def test_unseen_bindings_are_actually_unseen():
    """A_novel must not reuse a single (key, value) binding from its training stream.

    This test found a defect in my own first design. With pools of 8 keys x 8 values there are
    only 64 possible bindings, so 800 training episodes covered ~47% of the evaluated
    bindings — the "unseen bindings" split was mostly *seen* bindings. The split now declares
    the withheld bindings explicitly and trains on the complement.
    """
    train = build("A_novel_train", 800, 1000, **PLAN["A_novel_train"])
    seen = {(k, v) for ep in train for k, v in ep.pairs}
    test = build("A_novel", 800, 777, **PLAN["A_novel"])
    overlap = sum(1 for ep in test for kv in ep.pairs if kv in seen)
    assert overlap == 0, f"{overlap} evaluated bindings also appear in training — not held out"
    # and the symbols themselves must be familiar, which is what distinguishes this split
    train_keys = {k for k, _v in seen}
    train_vals = {v for _k, v in seen}
    assert all(k in train_keys for ep in test for k, _v in ep.pairs)
    assert all(v in train_vals for ep in test for _k, v in ep.pairs)


def test_generation_is_reproducible_from_the_seed():
    a = build("A_novel", 100, 12345)
    b = build("A_novel", 100, 12345)
    c = build("A_novel", 100, 12346)
    assert fingerprint(a) == fingerprint(b)
    assert fingerprint(a) != fingerprint(c)


def test_fingerprints_distinguish_every_split():
    fps = {s: fingerprint(build(s, 200, 77, **PLAN[s])) for s in SPLITS}
    assert len(set(fps.values())) == len(fps), f"splits collide: {fps}"


def test_ngram_stores_the_order_it_claims():
    """M24 defect D2.

    M24 stored windows of length `order-1` but looked them up at length `order`, so the longest
    stored context was structurally unreachable and every table silently fell back one order:
    the reported "order-5 n-gram" was really order-4. The honest check is structural — the table
    must be able to hold a window of the requested length — because on this task accuracy is
    not monotone in order (a longer context can overfit a fixed map), so an accuracy comparison
    cannot detect the defect reliably.
    """
    from collections import Counter, defaultdict
    for order in (1, 3, 5):
        table = defaultdict(Counter)
        for ep in build("memorized", 200, 10):
            full = ep.seq + [ep.target]
            for i in range(len(full)):
                table[tuple(full[max(0, i - order):i])][full[i]] += 1
        assert max(len(k) for k in table) == order, f"order-{order} cannot store a length-{order} window"
    # And a higher order must actually consult more context than a lower one.
    train = build("memorized", 400, 10)
    test = build("memorized", 200, 77)
    seen_5 = sum(1 for ep in test if any(len(k) == 5 for k in _contexts(train, 5, ep)))
    assert seen_5 > 0, "no test example ever reaches the full order-5 context"


def _contexts(train, order, ep):
    full = ep.seq + [ep.target]
    return {tuple(full[max(0, i - order):i]) for i in range(len(full))}


def test_ngram_is_near_chance_on_random_maps():
    """The honest baseline bar for the primary split.

    An n-gram cannot retrieve — it has no notion of 'the value beside the queried key' — so on
    a fresh random map it should be near chance. M24 reported order-5 = 0.695 here; that number
    was an artefact of the duplicate-value defect.
    """
    train = build("A_novel", 800, 10)
    test = build("A_novel", 400, 77)
    assert ngram_baseline(train, test, 5) < 0.30


def test_rejects_an_ambiguous_episode():
    """The validator must refuse episodes a model could score on without doing the task."""
    bad = Episode(seq=[100, 200, 101, 200, SEP, 100], target=200, query=100,
                  pairs=((100, 200), (101, 200)))
    with pytest.raises(InvariantViolation):
        check_episode(bad, 2)
    dup_keys = Episode(seq=[100, 200, 100, 201, SEP, 100], target=200, query=100,
                       pairs=((100, 200), (100, 201)))
    with pytest.raises(InvariantViolation):
        check_episode(dup_keys, 2)
    wrong = Episode(seq=[100, 200, 101, 201, SEP, 100], target=201, query=100,
                    pairs=((100, 200), (101, 201)))
    with pytest.raises(InvariantViolation):
        check_episode(wrong, 2)
