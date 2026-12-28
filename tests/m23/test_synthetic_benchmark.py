"""M23 §4/§5: pinned results of the synthetic contextual-learning benchmark.

The full harness lives in `tests/m23/synthetic_benchmark.py`. These tests are the guard rails:
they assert that (a) the harness can still learn what it is supposed to learn, and (b) the
headline negative result still reproduces, so a future architecture change is measured against
the same bar rather than a drifted one.

They are kept small enough to run in a couple of minutes. A full sweep is a script, not a test.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from synthetic_benchmark import (  # noqa: E402
    accuracy, build, c1_constant, c2_bigram, ngram_eval, retrieval, train, unigram_eval,
)
from skyla.native.kernel import NativeKernel  # noqa: E402
from skyla.native.train_kernel import init_kernel_weights  # noqa: E402


def _fit(fn, ctx, steps=400, seed=1, n_train=300):
    tr = build(fn, n_train, 10)
    k = NativeKernel(512, 64, 2, ctx)
    init_kernel_weights(k, seed=seed)
    train(k, tr, steps, 0.05, seed)
    return k, tr


def test_control_task_is_learnable():
    """GUARD. If this fails, the harness is broken and every negative result is suspect.

    A constant answer after SEP needs no attention. The model must learn it.
    """
    k, _ = _fit(c1_constant, ctx=6)
    assert accuracy(k, build(c1_constant, 100, 777)) > 0.95


def test_second_control_task_is_learnable():
    k, _ = _fit(c2_bigram, ctx=8)
    assert accuracy(k, build(c2_bigram, 100, 777)) > 0.95


def test_retrieval_is_not_learned_by_the_current_architecture():
    """The M23 headline negative result.

    This is a *characterisation* test, not an endorsement: it pins the fact that the current
    single-head architecture stays at chance on associative retrieval. If a redesign makes
    this fail by going UP, that is the success M23's criteria asked for and the test should be
    updated deliberately, with the new number recorded in the decision report.
    """
    k, _ = _fit(retrieval(2), ctx=6, steps=1200, n_train=600)
    acc = accuracy(k, build(retrieval(2), 200, 777))
    assert acc < 0.40, (
        f"retrieval accuracy is now {acc:.3f} (chance 0.50); the architecture may have "
        "gained the capability M23 could not find -- re-run docs/m23 measurements and "
        "update the decision report")


def test_ngram_baseline_answers_every_example():
    """Regression for my own bug: the baseline must never score itself only on cases it
    happens to have memorised. An unseen context must still yield a prediction."""
    tr = build(retrieval(4), 200, 10)
    te = build(retrieval(4), 50, 777)
    ok, bits = ngram_eval(tr, te, 5)
    assert 0.0 <= ok <= 1.0
    assert bits > 0.0 and bits < 20.0, "bits looks like a skipped/undefined case"


def test_unigram_baseline_is_frequency_bound():
    """On retrieval, a unigram can only pick the most frequent value, so it must be near
    chance-by-luck rather than right. Guards against a leaking baseline."""
    tr = build(retrieval(4), 400, 10)
    te = build(retrieval(4), 200, 777)
    ok, _ = unigram_eval(tr, te)
    assert ok < 0.30


def test_retrieval_task_requires_the_query():
    """The task must actually depend on the query, else it cannot discriminate models."""
    data = build(retrieval(2), 200, 5)
    # switching the query key must change the expected answer for a meaningful share of cases
    differs = sum(1 for (seq, tgt) in data
                  if seq[-1] != seq[0] and tgt != seq[1])
    assert differs > 50
