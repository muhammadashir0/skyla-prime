"""Tests for the hardware feasibility assessment.

The requirement is that measured values and estimates are clearly separated.
These tests enforce the separation mechanically rather than trusting the prose.
"""

from __future__ import annotations

import pytest

from skyla.prime.feasibility import (
    estimate_epoch_time,
    estimate_memory,
    feasibility_verdict,
    machine_facts,
    measure_forward_throughput,
    measure_training_step,
    recommended_plan,
)
from skyla.prime.model import PrimeConfig, init_params

CFG = PrimeConfig(vocab_size=512, n_layer=3, n_head=4, n_embd=48, block_size=64)


@pytest.fixture(scope="module")
def params():
    return init_params(CFG, seed=1)


# ---------------------------------------------------------------------------
# machine facts are read, not assumed
# ---------------------------------------------------------------------------

def test_machine_facts_report_real_values():
    f = machine_facts()
    assert f["implementation"] in ("CPython", "PyPy")
    assert f["cpu_count"] >= 1
    assert f["peak_rss_mb"] > 0
    # the environment is documented as pure-stdlib; if a framework were
    # present the feasibility reasoning would need revisiting
    assert isinstance(f["has_numpy"], bool)
    assert isinstance(f["has_torch"], bool)


# ---------------------------------------------------------------------------
# measurements are actually measured
# ---------------------------------------------------------------------------

def test_forward_throughput_is_positive_and_labelled_measured(params):
    m = measure_forward_throughput(CFG, params, n_tokens=32, repeats=2)
    assert m.measured is True
    assert m.units_per_second > 0
    assert m.seconds_per_unit > 0
    assert m.n_units == 32
    assert "median" in m.method


def test_training_step_costs_more_than_forward(params):
    """Backward should be materially more expensive than forward alone.

    This is not a correctness test of the model; it is a sanity check that the
    measurement is measuring the thing it claims to measure. A training step
    equal to or cheaper than a forward pass would mean backward was not run.
    """
    f = measure_forward_throughput(CFG, params, n_tokens=32, repeats=2)
    t = measure_training_step(CFG, params, n_tokens=32, repeats=1)
    assert t.seconds_per_unit > f.seconds_per_unit


# ---------------------------------------------------------------------------
# estimates declare themselves
# ---------------------------------------------------------------------------

def test_epoch_estimate_is_labelled_and_linear():
    e = estimate_epoch_time(1000, 0.01)
    assert e["kind"] == "estimate"
    assert e["epoch_seconds"] == pytest.approx(10.0)
    assert estimate_epoch_time(2000, 0.01)["epoch_seconds"] == pytest.approx(20.0)


def test_epoch_estimate_states_its_basis():
    e = estimate_epoch_time(1000, 0.01)
    assert "measured" in e["basis"]


def test_epoch_estimate_has_no_measured_claim():
    e = estimate_epoch_time(1000, 0.01)
    assert e.get("measured") is not True


# ---------------------------------------------------------------------------
# memory
# ---------------------------------------------------------------------------

def test_memory_estimate_separates_measured_from_estimated(params):
    m = estimate_memory(CFG, params)
    assert m["kind"] == "estimate"
    assert m["measured_fields"] == ["params_mb_measured_container"]
    assert m["params_mb_estimated"] > 0
    assert m["total_mb_estimated"] > m["params_mb_estimated"]
    # AdamW keeps two moments; that doubling must be visible
    assert m["adam_moments_mb_estimated"] == pytest.approx(
        2 * m["params_mb_estimated"])


def test_memory_total_is_under_the_stated_budget(params):
    """~3 GB budget. A 112k-parameter model must be nowhere near it."""
    m = estimate_memory(CFG, params)
    assert m["total_mb_estimated"] < 500


def test_memory_scales_with_model_width(params):
    wide = PrimeConfig(vocab_size=512, n_layer=3, n_head=4, n_embd=96,
                       block_size=64)
    assert estimate_memory(wide)["total_mb_estimated"] > \
        estimate_memory(CFG)["total_mb_estimated"]


# ---------------------------------------------------------------------------
# verdict thresholds are policy, and must behave at the boundary
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spt,corpus,expected", [
    (0.0001, 1_000_000, "feasible"),                    # 100 s
    (0.04, 560_000, "feasible-with-monitoring"),        # 6.2 h
    (0.08, 560_000, "not-feasible-in-pure-python"),     # 12.4 h, over budget
    (0.039, 560_000, "feasible-with-monitoring"),
])
def test_verdict_thresholds(spt, corpus, expected):
    v = feasibility_verdict(measured_seconds_per_token=spt, corpus_tokens=corpus)
    assert v["decision"] == expected


def test_verdict_blocks_long_runs_when_infeasible():
    v = feasibility_verdict(measured_seconds_per_token=0.5, corpus_tokens=10_000_000)
    assert v["long_run_allowed"] is False
    assert v["decision"] == "not-feasible-in-pure-python"


def test_verdict_allows_short_runs():
    v = feasibility_verdict(measured_seconds_per_token=0.0001, corpus_tokens=1000)
    assert v["long_run_allowed"] is True


def test_verdict_explains_why_and_is_an_estimate():
    v = feasibility_verdict(measured_seconds_per_token=0.01, corpus_tokens=1000)
    assert v["kind"] == "estimate"
    assert "constraint" in v["why"]
    assert "tokens" in v["why"]


def test_chinchilla_reference_is_reported_not_hidden():
    """20 tokens/param is the reference point; the gap must be visible."""
    v = feasibility_verdict(measured_seconds_per_token=0.04, corpus_tokens=560_000)
    assert v["epochs_to_reach_chinchilla_20x"] == 20.0
    assert v["hours_for_chinchilla_20x_estimated"] > v["epoch_hours_estimated"]


# ---------------------------------------------------------------------------
# recommendation respects restrictions
# ---------------------------------------------------------------------------

def test_plan_forbids_gpu_and_frameworks():
    v = feasibility_verdict(measured_seconds_per_token=0.04, corpus_tokens=560_000)
    r = recommended_plan(v, n_params=112_560)
    joined = " ".join(r["explicitly_not_planned"]).lower()
    assert "gpu" in joined
    assert "framework" in joined
    assert r["kind"] == "estimate"


def test_plan_reports_the_achieved_ratio_not_an_aspiration():
    v = feasibility_verdict(measured_seconds_per_token=0.04, corpus_tokens=560_000)
    r = recommended_plan(v, n_params=112_560)
    assert r["tokens_seen_per_param_estimated"] > 0
    assert r["verdict"]


def test_plan_epochs_are_derived_from_the_budget():
    v = feasibility_verdict(measured_seconds_per_token=0.04, corpus_tokens=560_000)
    r = recommended_plan(v, n_params=112_560)
    assert r["epochs_within_budget_estimated"] == pytest.approx(
        r["budget_hours"] / v["epoch_hours_estimated"])
