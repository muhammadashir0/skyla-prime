"""Tests for the controlled experiment harness.

The harness exists to make a comparison honest. These tests check that it
refuses to be dishonest: that it does not invent a bits/byte figure without a
byte denominator, that it carries its caveats in the output, and that a failed
arm does not silently disappear.
"""

from __future__ import annotations

import json

import pytest

from skyla.prime.experiments import ArmResult, compare, write_results
from skyla.prime.model import count_params
from skyla.prime.v02 import (
    PrimeConfigV2,
    Variant,
    count_params_v2,
    default_variants,
    init_params_v2,
    residual_growth,
)


def _arm(name="a", bpb=3.5, status="ok", error=""):
    return ArmResult(
        name=name, description="d", fingerprint="f", n_params=112560,
        steps=10, seed=1337, seconds=1.0, peak_rss_mb=10.0,
        train_loss_first=6.0, train_loss_last=5.0,
        val_bits_per_byte=bpb, val_evaluated_tokens=100,
        val_evaluated_bytes=400, clip_fraction=0.5,
        resid_growth_before=1.6, resid_growth_after=6.0,
        param_fingerprint="p", status=status, error=error,
    )


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

def test_v2_layout_matches_v01_parameter_count():
    """v0.2 must not change the parameter count, or comparisons are confounded."""
    v1 = PrimeConfigV2(vocab_size=512, n_layer=3, n_head=4, n_embd=48,
                       block_size=64)
    assert count_params_v2(v1) == 112_560


def test_config_rejects_bad_head_division():
    with pytest.raises(ValueError):
        PrimeConfigV2(n_embd=48, n_head=5)


def test_config_rejects_unknown_positional_scheme():
    with pytest.raises(ValueError, match="positional"):
        PrimeConfigV2(positional="alibi")


def test_config_fingerprint_changes_with_architecture():
    a = PrimeConfigV2(n_embd=48)
    b = PrimeConfigV2(n_embd=64)
    assert a.fingerprint() != b.fingerprint()


# ---------------------------------------------------------------------------
# the initialisation fix
# ---------------------------------------------------------------------------

def test_scaled_init_reduces_residual_growth():
    """The measurement the initialisation change is justified by.

    v0.1's flat std=0.02 grows the residual stream; the depth-scaled output
    projections keep it near flat. If this ever stops holding, the architectural
    justification for the change is gone and must be revisited.
    """
    base = dict(vocab_size=512, n_layer=3, n_head=4, n_embd=48, block_size=64)
    unscaled = PrimeConfigV2(**base, resid_init_scale=False)
    scaled = PrimeConfigV2(**base, resid_init_scale=True)

    g_unscaled = residual_growth(unscaled, init_params_v2(unscaled, seed=1337))
    g_scaled = residual_growth(scaled, init_params_v2(scaled, seed=1337))

    assert g_scaled["growth_factor"] < g_unscaled["growth_factor"]
    assert 0.5 <= g_scaled["growth_factor"] <= 2.0


def test_init_is_deterministic_given_a_seed():
    cfg = PrimeConfigV2()
    a = init_params_v2(cfg, seed=5)
    b = init_params_v2(cfg, seed=5)
    assert a["layers"][0]["wproj"] == b["layers"][0]["wproj"]
    c = init_params_v2(cfg, seed=6)
    assert a["layers"][0]["wproj"] != c["layers"][0]["wproj"]


def test_rotary_leaves_the_position_table_zeroed():
    cfg = PrimeConfigV2(positional="rotary")
    p = init_params_v2(cfg, seed=1)
    assert all(v == 0.0 for row in p["wpe"] for v in row), \
        "with rotary the learned table must be inert, not silently trained"


# ---------------------------------------------------------------------------
# variants
# ---------------------------------------------------------------------------

def test_default_variants_change_one_factor_at_a_time():
    arms = default_variants()
    names = [a.name for a in arms]
    assert names[0] == "v0.1-baseline"
    assert len(names) == len(set(names))
    # the baseline must not use the scaled init; that is the whole point
    assert arms[0].config.resid_init_scale is False
    for arm in arms[1:]:
        assert arm.config.resid_init_scale is True


def test_variant_fingerprint_covers_optimiser_settings():
    v = Variant("x", "d", PrimeConfigV2(), lr=2e-3, grad_clip=5.0)
    w = Variant("x", "d", PrimeConfigV2(), lr=3e-3, grad_clip=5.0)
    assert v.fingerprint() != w.fingerprint()


def test_variant_fingerprint_covers_seed():
    a = Variant("x", "d", PrimeConfigV2(), seed=1)
    b = Variant("x", "d", PrimeConfigV2(), seed=2)
    assert a.fingerprint() != b.fingerprint()


# ---------------------------------------------------------------------------
# comparison honesty
# ---------------------------------------------------------------------------

def test_comparison_ranks_on_validation_bits_per_byte():
    c = compare([_arm("slow", 3.9), _arm("good", 3.1)])
    assert [r["name"] for r in c["rows"]] == ["good", "slow"]


def test_comparison_reports_delta_against_the_baseline():
    c = compare([_arm("v0.1-baseline", 4.0), _arm("candidate", 3.5)])
    row = next(r for r in c["rows"] if r["name"] == "candidate")
    assert row["delta_vs_baseline"] == pytest.approx(-0.5)
    assert row["better_than_baseline"] is True


def test_comparison_never_invents_a_bits_per_byte_figure():
    """An arm with no byte denominator is not ranked, and says why."""
    c = compare([_arm("measured", 3.5), _arm("unmeasured", None)])
    assert c["n_scored"] == 1
    assert c["unscored_arms"][0]["name"] == "unmeasured"
    assert "not invented" in c["unscored_arms"][0]["reason"]


def test_failed_arms_are_reported_not_dropped():
    c = compare([_arm("ok"), _arm("broken", None, status="error",
                                  error="ValueError: boom")])
    assert c["n_arms"] == 2
    assert c["failed_arms"][0]["name"] == "broken"
    assert "boom" in c["failed_arms"][0]["error"]


def test_comparison_carries_caveats_in_the_output():
    """A caller rendering this dict cannot avoid the caveats."""
    c = compare([_arm("a", 3.5), _arm("b", 3.6)])
    text = " ".join(c["caveats"]).lower()
    assert "single seed" in text
    assert "training loss" in text
    assert "test split" in text
    assert "not evaluated" in text
    assert "reasoning" in text


def test_comparison_handles_no_baseline_gracefully():
    c = compare([_arm("a", 3.5), _arm("b", 3.6)])
    assert all(r["delta_vs_baseline"] is None for r in c["rows"])


def test_comparison_of_nothing_is_empty():
    c = compare([])
    assert c["rows"] == [] and c["n_arms"] == 0


# ---------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------

def test_results_are_written_with_the_corpus_version(tmp_path):
    p = write_results([_arm()], tmp_path / "r.json", corpus_version="v2-abc")
    data = json.loads(p.read_text())
    assert data["corpus_version"] == "v2-abc"
    assert data["schema"] == "skyla-experiments/1"
    assert data["arms"][0]["name"] == "a"
    assert "caveats" in data["comparison"]


def test_written_results_round_trip(tmp_path):
    p = write_results([_arm("x", 3.2)], tmp_path / "r.json", corpus_version="v")
    data = json.loads(p.read_text())
    assert data["arms"][0]["val_bits_per_byte"] == 3.2
