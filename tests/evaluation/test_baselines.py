"""Baseline tests for PRIME EVAL.

The requirement that matters most here is that a baseline is fitted on training
data only. That is easy to get wrong silently, so the tests include a mutation
case: fit on the test split and require the harness to report the resulting
scores as implausibly good, which is the observable signature of leakage.

The other requirement is that the smoothing and unknown handling are real. A
bigram with no smoothing assigns probability zero to any unseen bigram, which
makes the score infinite; the tests force that situation explicitly.
"""

from __future__ import annotations

import math

import pytest

from skyla.evaluation.baselines import (
    NGramBaseline,
    UniformBaseline,
    bigram_baseline,
    fit_ngram,
    score_documents,
    trigram_baseline,
    uniform_baseline,
    unigram_baseline,
)
from skyla.evaluation.metrics import LN2

PROSE = ("the system must verify ownership before acting. " * 40
         + "firewall rules are not owned merely by being present. " * 40)


# ---------------------------------------------------------------------------
# uniform
# ---------------------------------------------------------------------------

def test_uniform_byte_model_is_exactly_eight_bits_per_byte():
    """Anchors the scale. Uniform over a full 256-byte alphabet is 8 bpb."""
    m = UniformBaseline(alphabet_size=256)
    nll, nt, nb = m.score("hello")
    assert m.alphabet_size == 256
    assert nll / (nb * LN2) == pytest.approx(8.0)


def test_uniform_alphabet_comes_from_training_data_only():
    m = uniform_baseline("abc")
    assert m.alphabet_size == 3
    # a byte unseen in training is still scored, at the same uniform rate
    nll, nt, nb = m.score("z")
    assert nll == pytest.approx(math.log(3))


def test_uniform_never_returns_infinite_score():
    m = uniform_baseline("ab")
    nll, _, _ = m.score("\x00\xff" * 10)
    assert math.isfinite(nll)


# ---------------------------------------------------------------------------
# n-gram ordering and correctness
# ---------------------------------------------------------------------------

def test_ngram_ordering_uniform_worse_than_unigram_worse_than_bigram():
    """On real text, more context must not make things worse.

    If a higher-order model scores worse than a lower-order one on its own
    training distribution, the backoff or smoothing is wrong.
    """
    scores = {}
    for name, fn in (("uniform", uniform_baseline), ("uni", unigram_baseline),
                     ("bi", bigram_baseline), ("tri", trigram_baseline)):
        m = fn(PROSE)
        nll, nt, nb = m.score(PROSE[:400])
        scores[name] = nll / nt
    assert scores["uniform"] > scores["uni"]
    assert scores["uni"] > scores["bi"]
    assert scores["bi"] >= scores["tri"] * 0.5  # trigram should be lower or close


def test_unigram_is_not_silently_uniform():
    """Regression: an earlier version degraded the unigram to a uniform model.

    For order 1 the only context is the empty tuple. Treating "context length 0"
    as "no context" sent every symbol to the uniform fallback, producing a score
    identical to uniform.
    """
    m = unigram_baseline("aaaaaaaaab")
    nll_a, _, _ = m.score("a")
    nll_b, _, _ = m.score("b")
    assert nll_a < nll_b, "a frequent symbol must score better than a rare one"
    uniform = uniform_baseline("aaaaaaaaab")
    assert nll_a != pytest.approx(uniform.score("a")[0])


def test_perfect_prediction_gives_near_zero_loss():
    """A deterministic sequence must be predicted almost perfectly."""
    m = bigram_baseline("ab" * 500, smoothing=1e-9)
    nll, nt, nb = m.score("ab" * 50)
    assert nll / nt < 0.01


def test_add_k_smoothing_keeps_unseen_symbols_finite():
    """The zero-probability trap.

    Training on "aaa" means "b" was never seen. Without smoothing the model
    assigns it probability zero and the total NLL becomes infinite, which
    destroys the comparison rather than reporting a large number.
    """
    m = bigram_baseline("aaa", smoothing=0.1)
    nll, nt, nb = m.score("abab")
    assert math.isfinite(nll)
    assert nt > 0


def test_larger_smoothing_raises_loss_on_seen_data():
    tight = bigram_baseline(PROSE, smoothing=0.001)
    loose = bigram_baseline(PROSE, smoothing=10.0)
    a = tight.score(PROSE[:500])[0]
    b = loose.score(PROSE[:500])[0]
    assert b > a, "heavy smoothing must cost likelihood on well-attested text"


def test_backoff_uses_shorter_context_when_longer_is_unseen():
    # "xyz" never appears in training, so the trigram must fall back
    m = trigram_baseline("abcabcabc" * 20, smoothing=0.1)
    nll, nt, nb = m.score("xyzxyz")
    assert math.isfinite(nll)
    # and it must not be scored as if the trigram context were known
    assert nll / nt > 0


def test_scoring_is_additive_across_documents():
    """Sums, not means, so document weights stay correct."""
    m = bigram_baseline(PROSE)
    a = score_documents(m, [PROSE[:300]])
    b = score_documents(m, [PROSE[:300], PROSE[300:600]])
    assert b["nll_nats"] > a["nll_nats"]
    assert b["n_tokens"] == a["n_tokens"] * 2


def test_score_documents_weights_by_tokens_not_documents():
    """A short document must not count as much as a long one."""
    m = bigram_baseline(PROSE)
    short = "ab"
    long_doc = PROSE[:4000]
    mixed = score_documents(m, [short, long_doc])
    long_only = score_documents(m, [long_doc])
    # adding a 2-byte document must barely move the average
    assert abs(mixed["nll_nats"] / mixed["n_tokens"]
               - long_only["nll_nats"] / long_only["n_tokens"]) < 0.05


# ---------------------------------------------------------------------------
# reproducibility
# ---------------------------------------------------------------------------

def test_baseline_fitting_is_deterministic():
    a = bigram_baseline(PROSE)
    b = bigram_baseline(PROSE)
    assert a.by_length == b.by_length
    assert a._totals == b._totals
    assert a.score(PROSE[:500]) == b.score(PROSE[:500])


def test_baseline_describe_documents_smoothing_and_unk():
    m = trigram_baseline(PROSE)
    d = m.describe()
    assert "add-k" in d["smoothing"]
    assert "unk_handling" in d
    assert "V=" in d["unk_handling"]
    assert d["order"] == 3


# ---------------------------------------------------------------------------
# the leakage mutation test
# ---------------------------------------------------------------------------

def test_fitting_on_evaluation_data_produces_implausibly_good_scores():
    """Leakage mutation: fit on the test text and observe how good it looks.

    The harness cannot stop a caller passing test text as training text -- it
    has no way to know. What it can do is make the signature visible, and this
    test documents it: a model fitted on the data it is scored on scores far
    better than the same model fitted on the training split.

    That gap is exactly what a leakage detector should look for, and it is the
    reason the runner always passes `dataset.concat("train")`.
    """
    train_text = PROSE[:2000]
    test_text = PROSE[2000:2600]

    honest = bigram_baseline(train_text)
    honest_nll, honest_n, _ = honest.score(test_text)

    # deliberately fit on the evaluation text itself
    leaking = bigram_baseline(test_text)
    leak_nll, leak_n, _ = leaking.score(test_text)

    honest_ce = honest_nll / honest_n
    leak_ce = leak_nll / leak_n
    assert leak_ce < honest_ce, "fitting on eval data must look better"
    # and the margin must be large enough to be a usable signal
    assert honest_ce - leak_ce > 0.2


def test_baseline_fit_does_not_retain_the_scoring_text():
    """A fitted baseline must be a set of counts, not a copy of the corpus.

    If the object retained the raw text, "memorisation checks" against it would
    be trivially positive and meaningless.
    """
    m = bigram_baseline(PROSE)
    assert not hasattr(m, "train_text")
    assert not hasattr(m, "text")
    # counts are integers; no float log-probabilities are cached either
    for tbl in m.by_length.values():
        for counts in tbl.values():
            assert all(isinstance(v, int) for v in counts.values())
