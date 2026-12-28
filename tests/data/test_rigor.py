"""Comparisons carry an interval or are refused.

This project's history contains a difference reported from a single seed and a
retracted t-statistic. The fix is not discipline; it is that the comparison
function returns an interval.
"""
from __future__ import annotations

import pytest

from skyla.data import rigor


def test_bootstrap_returns_an_interval_containing_the_mean():
    vals = [4.0, 4.1, 3.9, 4.05, 3.95, 4.02]
    iv = rigor.bootstrap_mean(vals)
    assert iv.low <= iv.estimate <= iv.high
    assert iv.n == len(vals)
    assert "bootstrap" in iv.method


def test_bootstrap_is_deterministic_for_a_seed():
    # A sample with real spread: with four values in a narrow band the resampled
    # mean can land on the same percentiles for different seeds, which would
    # assert nothing about determinism.
    vals = [1.0, 2.5, 4.0, 6.5, 9.0, 3.25, 7.75, 5.5]
    a = rigor.bootstrap_mean(vals, seed=7)
    b = rigor.bootstrap_mean(vals, seed=7)
    assert (a.low, a.high) == (b.low, b.high)
    c = rigor.bootstrap_mean(vals, seed=8)
    assert (a.low, a.high) != (c.low, c.high)


def test_bootstrap_refuses_too_few_resamples():
    with pytest.raises(rigor.ComparisonError, match="resamples"):
        rigor.bootstrap_mean([1.0, 2.0], n_resamples=10)


def test_bootstrap_refuses_an_empty_sample():
    with pytest.raises(rigor.ComparisonError):
        rigor.bootstrap_mean([])


def test_interval_is_never_wider_than_the_observed_range():
    """A stated limitation, asserted so it cannot be forgotten."""
    vals = [1.0, 1.0, 1.0, 5.0]
    iv = rigor.bootstrap_mean(vals)
    assert iv.low >= min(vals) - 1e-9
    assert iv.high <= max(vals) + 1e-9


def test_difference_reports_excludes_zero():
    a = [4.10, 4.12, 4.08, 4.11, 4.09, 4.10, 4.13, 4.07]
    b = [3.80, 3.82, 3.78, 3.81, 3.79, 3.83, 3.77, 3.80]
    d = rigor.difference_of_means(a, b)
    assert d["difference"] < 0
    assert d["excludes_zero"] is True
    assert "does not establish that the difference is meaningful" in d["caveat"]


def test_difference_of_overlapping_samples_does_not_exclude_zero():
    a = [4.0, 4.2, 3.8, 4.1]
    b = [4.05, 4.15, 3.85, 4.0]
    d = rigor.difference_of_means(a, b)
    assert d["low"] <= 0.0 <= d["high"]
    assert d["excludes_zero"] is False


def test_difference_requires_both_samples():
    with pytest.raises(rigor.ComparisonError):
        rigor.difference_of_means([1.0], [])


def test_cohens_d_applies_the_small_sample_correction():
    a = [1.0, 2.0, 3.0, 4.0]
    b = [2.0, 3.0, 4.0, 5.0]
    r = rigor.cohens_d(a, b)
    assert abs(r["hedges_g"]) < abs(r["d"])
    assert "not a probability" in r["caveat"]


def test_cohens_d_refuses_zero_variance():
    with pytest.raises(rigor.ComparisonError, match="zero pooled variance"):
        rigor.cohens_d([1.0, 1.0], [1.0, 1.0])


def test_summarise_reports_n_and_sd():
    s = rigor.summarise([1.0, 2.0, 3.0], label="x")
    assert s["n"] == 3
    assert s["mean"] == 2.0
    assert s["label"] == "x"


def test_summarise_handles_a_single_value():
    s = rigor.summarise([2.0])
    assert s["n"] == 1 and s["sd"] == 0.0


def test_summarise_handles_empty():
    assert rigor.summarise([])["n"] == 0
