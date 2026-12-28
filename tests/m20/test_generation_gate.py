"""Tests for the mechanical generation gate.

Context. A candidate trained on a synthetic corpus of near-identical records reported
"+4.13 bits" of holdout improvement, then produced "the membrane is a phospholipid
bilayer" for "Water is" and "Plants use light". Bits-per-character had improved because
the template was memorised. The pipeline approved and deployed it, because
`generation_check=None` meant "not run" and stage_approve accepted that.

These tests pin three things:
  1. the check is computable and separates measured real/memorised outputs;
  2. "not run" is a refusal, not a default pass;
  3. a running pipeline performs the check itself rather than trusting the caller.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.m17 import pipeline as P  # noqa: E402

CHAMPION = "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json"


# --------------------------------------------------------------- pure functions
def test_cross_share_is_low_for_unrelated_outputs():
    outs = ["the cat sat on the mat",
            "economic growth slowed in the quarter",
            "photosynthesis converts light into sugar"]
    assert P._cross_share(outs) < 0.1


def test_cross_share_is_high_for_memorised_outputs():
    """The real failure mode: one template emitted for three unrelated prompts."""
    t = "the membrane is a phospholipid bilayer that separates the cell from its environment"
    outs = [t, t.replace("separates", "controls"), t + " and more"]
    assert P._cross_share(outs) > 0.5


def test_cross_share_threshold_sits_between_the_two_measurements():
    """The threshold must not be an arbitrary round number; it must separate the cases."""
    unrelated = ["alpha beta gamma delta", "one two three four", "red green blue violet"]
    memorised = ["the same sentence again and again",
                 "the same sentence again and again now",
                 "the same sentence again and again today"]
    assert P._cross_share(unrelated) < P.GEN_MAX_CROSS_SHARE < P._cross_share(memorised)


# ------------------------------------------------------------------- the gate
def test_missing_generation_check_is_a_refusal_not_a_default_pass():
    ev = P.StageResult("evaluate", True, {}, "")
    for value in (None, False):
        r = P.stage_approve(ev, reviewer="someone", rationale="because", 
                            generation_check=value)
        assert not r.passed, f"generation_check={value!r} must not be approvable"
        assert "generation" in r.reason.lower()


def test_reviewer_still_cannot_approve_when_the_check_failed():
    ev = P.StageResult("evaluate", True, {}, "")
    r = P.stage_approve(ev, reviewer="someone", rationale="because",
                        generation_check=False)
    assert not r.passed
    assert "FAILED" in r.reason


def test_only_an_explicit_pass_plus_reviewer_approves():
    ev = P.StageResult("evaluate", True, {}, "")
    assert not P.stage_approve(ev, reviewer=None, rationale="x",
                               generation_check=True).passed
    assert not P.stage_approve(ev, reviewer="r", rationale=None,
                               generation_check=True).passed
    assert P.stage_approve(ev, reviewer="r", rationale="x",
                           generation_check=True).passed


# ------------------------------------------------------- against a real checkpoint
@pytest.mark.slow
def test_champion_fails_the_mechanical_check_on_repetition():
    """The current champion repeats a bigram over and over; that is M19 gate G6.

    If this ever starts passing, either the champion improved or the threshold was
    loosened -- both need to be noticed rather than absorbed silently.
    """
    r = P.mechanical_generation_check(CHAMPION)
    assert not r.passed, "champion now passes; confirm this is a real change"
    assert r.metrics["samples"][0]["max_repeat"] > P.GEN_MAX_REPEAT


@pytest.mark.slow
def test_check_reports_what_it_does_not_establish():
    r = P.mechanical_generation_check(CHAMPION)
    assert "coherence" in r.metrics["does_not_establish"].lower()
    # a passing mechanical check must never be readable as "quality verified"
    assert "human review" in r.metrics["does_not_establish"].lower()
