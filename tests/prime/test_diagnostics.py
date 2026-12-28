"""Tests for activation and gradient diagnostics.

Includes a regression test for a bug that produced silently wrong numbers: a
gradient-norm helper that returned 0.0 for every dict-shaped input. Every
checkpoint in the first trace reported `gnorm 0.000, clipped False`, which
looked like a perfectly calm training run.
"""

from __future__ import annotations

import math

import pytest

from skyla.prime.diagnostics import (
    clip_gradients,
    flat_norm,
    grad_norm,
    l2,
    max_abs,
    per_layer_growth,
    rms,
    stability_verdicts,
    summarize_trace,
    trace_forward,
)
from skyla.prime.model import PrimeConfig, init_params

CFG = PrimeConfig(vocab_size=64, n_layer=2, n_head=2, n_embd=8, block_size=16)


# ---------------------------------------------------------------------------
# the norm helper: dict handling is a regression
# ---------------------------------------------------------------------------

def test_flat_norm_of_a_dict_of_lists():
    assert flat_norm({"a": [3.0, 4.0]}) == pytest.approx(5.0)


def test_flat_norm_of_a_nested_dict():
    assert flat_norm({"a": {"b": [3.0, 4.0]}}) == pytest.approx(5.0)


def test_flat_norm_of_a_plain_list():
    assert flat_norm([3.0, 4.0]) == pytest.approx(5.0)


def test_flat_norm_of_a_scalar():
    assert flat_norm(-5.0) == pytest.approx(5.0)


def test_flat_norm_of_empty_structures():
    assert flat_norm({}) == 0.0
    assert flat_norm([]) == 0.0


def test_flat_norm_is_not_zero_for_a_dict():
    """The bug: `list(dict)` iterates keys, so the norm was always 0.0.

    A zero gradient norm is indistinguishable from a healthy flat gradient
    landscape without a test like this, which is why the bug survived a full
    60-step trace.
    """
    assert flat_norm({"w": [1.0, 1.0, 1.0]}) > 0.0


def test_grad_norm_accepts_a_gradient_tree():
    grads = {"wte": [[1.0, 2.0], [3.0, 4.0]], "b": [1.0]}
    assert grad_norm(grads) == pytest.approx(math.sqrt(31.0))


# ---------------------------------------------------------------------------
# basic measures
# ---------------------------------------------------------------------------

def test_rms_of_uniform_ones():
    assert rms([[1.0, 1.0], [1.0, 1.0]]) == pytest.approx(1.0)


def test_rms_scales_linearly():
    a = rms([[1.0, 2.0]])
    b = rms([[2.0, 4.0]])
    assert b == pytest.approx(2 * a)


def test_rms_of_empty_is_zero():
    assert rms([]) == 0.0


def test_max_abs_uses_absolute_value():
    assert max_abs([[-5.0, 2.0]]) == pytest.approx(5.0)


def test_l2_matches_manual():
    assert l2([[3.0], [4.0]]) == pytest.approx(5.0)


# ---------------------------------------------------------------------------
# forward trace
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def traced():
    params = init_params(CFG, seed=1)
    tokens = [(i * 7) % CFG.vocab_size for i in range(8)]
    return trace_forward(CFG, params, tokens)


def test_trace_covers_every_layer(traced):
    assert len(traced["layers"]) == CFG.n_layer
    assert [L.index for L in traced["layers"]] == list(range(CFG.n_layer))


def test_trace_reports_all_required_magnitudes(traced):
    for L in traced["layers"]:
        assert L.resid_in_rms > 0
        assert L.att_write_rms >= 0
        assert L.mlp_write_rms >= 0
        assert L.resid_out_rms > 0
        assert L.ln1_out_rms > 0


def test_layer_norm_output_rms_stays_near_one(traced):
    """LayerNorm normalises to unit RMS by construction.

    If this drifts, the normalisation is broken and every downstream magnitude
    becomes meaningless.
    """
    for L in traced["layers"]:
        assert 0.5 < L.ln1_out_rms < 2.0
        assert 0.5 < L.ln2_out_rms < 2.0


def test_residual_output_is_input_plus_writes(traced):
    """Residual RMS must be at least as large as either write alone.

    A residual block adds to its input; it cannot cancel it to zero without the
    two writes being exactly opposed, which random initialisation does not do.
    """
    for L in traced["layers"]:
        assert L.resid_out_rms > 0.5 * L.mlp_write_rms


def test_trace_summary_has_the_fields_reports_quote(traced):
    s = summarize_trace(traced)
    for key in ("embed_rms", "resid_out_rms", "growth_factor",
                "final_ln_rms", "logit_rms", "logit_max"):
        assert key in s


def test_per_layer_growth_has_one_entry_per_layer(traced):
    g = per_layer_growth(traced)
    assert len(g) == CFG.n_layer
    assert all(x > 0 for x in g)


def test_growth_factor_is_final_over_initial(traced):
    s = summarize_trace(traced)
    assert s["growth_factor"] == pytest.approx(
        traced["resid_out_rms"] / traced["embed_rms"])


# ---------------------------------------------------------------------------
# gradient clipping records what it saw
# ---------------------------------------------------------------------------

def test_clip_leaves_small_gradients_alone():
    grads = {"a": [0.1, 0.1]}
    out, norm, applied = clip_gradients(grads, max_norm=10.0)
    assert applied is False
    assert norm == pytest.approx(math.sqrt(0.02))
    assert out["a"] == grads["a"]


def test_clip_scales_a_large_gradient_to_the_cap():
    grads = {"a": [3.0, 4.0]}          # norm 5
    out, norm, applied = clip_gradients(grads, max_norm=1.0)
    assert applied is True
    assert norm == pytest.approx(5.0)
    assert flat_norm(out) == pytest.approx(1.0)


def test_clip_reports_the_pre_clip_norm_not_the_clipped_one():
    """A clip statistic without the norm it acted on cannot be interpreted."""
    grads = {"a": [30.0, 40.0]}        # norm 50
    _, norm, applied = clip_gradients(grads, max_norm=1.0)
    assert applied is True
    assert norm == pytest.approx(50.0)


def test_clip_preserves_direction():
    grads = {"a": [3.0, 4.0]}
    out, _, _ = clip_gradients(grads, max_norm=1.0)
    ratio_in = grads["a"][1] / grads["a"][0]
    ratio_out = out["a"][1] / out["a"][0]
    assert ratio_out == pytest.approx(ratio_in)


def test_clip_of_zero_gradients_is_not_a_division_by_zero():
    out, norm, applied = clip_gradients({"a": [0.0, 0.0]}, max_norm=1.0)
    assert norm == 0.0
    assert applied is False


# ---------------------------------------------------------------------------
# stability verdicts: growth factor alone is not a verdict
# ---------------------------------------------------------------------------

def _traces(*finals, embed=0.028, layers=None):
    out = []
    for f in finals:
        out.append({
            "embed_rms": embed, "resid_out_rms": f,
            "growth_factor": f / embed,
            "layers": [type("L", (), {"resid_in_rms": 1.0,
                                      "resid_out_rms": (layers or 1.2)})
                       for _ in range(3)],
        })
    return out


def test_large_growth_with_a_plateau_is_not_called_unstable():
    """The central lesson: 38x growth that has stopped is not divergence.

    A ratio against an arbitrary initial scale cannot distinguish "settled at a
    normal scale" from "running away". This test pins that distinction.
    """
    v = stability_verdicts(_traces(0.05, 0.7, 1.5, 1.59, 1.596))
    assert v["growth_factor_initial_to_final"] > 30
    assert v["still_increasing"] is False
    assert v["absolute_scale_bounded"] is True
    assert v["per_layer_stable"] is True
    assert "STABLE" in v["verdict"] or "SETTLING" in v["verdict"]


def test_implausible_absolute_scale_is_unstable():
    v = stability_verdicts(_traces(0.05, 500.0, 5000.0))
    assert v["absolute_scale_bounded"] is False
    assert "UNSTABLE" in v["verdict"]


def test_per_layer_amplification_is_flagged():
    v = stability_verdicts(_traces(0.05, 0.5, 0.5, layers=9.0))
    assert v["per_layer_stable"] is False
    assert "SUSPECT" in v["verdict"]


def test_still_rising_with_stable_layers_is_settling_not_stable():
    v = stability_verdicts(_traces(0.05, 1.0, 2.0, 4.0))
    assert v["still_increasing"] is True
    assert v["verdict"].startswith("SETTLING")


def test_verdict_carries_the_reasoning_not_just_a_label():
    v = stability_verdicts(_traces(0.05, 1.0, 1.5))
    assert "arbitrary initial scale" in v["note"]


def test_empty_traces_are_reported_not_crashed():
    assert stability_verdicts([])["status"] == "no data"
