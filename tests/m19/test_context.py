"""Regression tests for the M19 context evaluation (G-CAP-2 / §9).

The tests that matter here are the ones that pin *past* mistakes. Each corresponds to a
failure that actually happened in M17 or in the first draft of this M19 harness, and would
have shipped a wrong conclusion.
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.m19_context import (  # noqa: E402
    build_examples, check_length_matched, check_position_balance,
)


class FakeDoc:
    def __init__(self, text, source_id, doc_id):
        self.text, self.source_id, self.doc_id = text, source_id, doc_id


class FakeTok:
    """Deterministic tokenizer: one token per whitespace word, ids from a hash."""

    def encode(self, text):
        return [(abs(hash(w)) % 400) + 1 for w in text.split()]


def make_docs(n=40, sources=("bio", "dlg", "euclid")):
    rng = random.Random(0)
    docs = []
    for i in range(n):
        src = sources[i % len(sources)]
        words = [f"w{rng.randrange(500)}" for _ in range(600)]
        docs.append(FakeDoc(" ".join(words), src, f"{src}-{i}"))
    return docs


# ------------------------------------------------------------- the regression tests
def test_present_and_replaced_are_length_matched():
    """M17 false positive: conditions differed in length, so length explained the gap."""
    items = build_examples(make_docs(), FakeTok(), 30, seed=1)
    assert not check_length_matched(items)
    for it in items:
        assert len(it["relevant"]) == len(it["unrelated"])


def test_unrelated_context_comes_from_a_different_source():
    """If `replaced` used the same source it would be near-relevant, not unrelated."""
    items = build_examples(make_docs(), FakeTok(), 30, seed=1)
    for it in items:
        assert it["other_source"] != it["source"]


def test_probe_position_is_not_constant():
    """M17 false positive: a fixed probe position lets position alone predict the label."""
    items = build_examples(make_docs(), FakeTok(), 60, seed=2)
    positions = {it["probe_pos_in_context"] for it in items}
    assert len(positions) > 10, "probe position is a shortcut"
    assert not check_position_balance(items)


def test_position_check_catches_a_constant_position():
    """Negative control: the checker must reject an intentionally broken design."""
    items = build_examples(make_docs(), FakeTok(), 20, seed=3)
    for it in items:
        it["probe_pos_in_context"] = 0        # the M17 defect, injected
    problems = check_position_balance(items)
    assert problems, "position checker failed to notice a constant probe position"


def test_length_check_catches_a_mismatch():
    """Negative control: unequal condition lengths must be rejected, not tolerated."""
    items = build_examples(make_docs(), FakeTok(), 10, seed=4)
    items[0]["unrelated"] = items[0]["unrelated"][:-5]
    assert check_length_matched(items)


def test_construction_is_reproducible_for_a_seed():
    a = build_examples(make_docs(), FakeTok(), 15, seed=99)
    b = build_examples(make_docs(), FakeTok(), 15, seed=99)
    assert a == b, "same seed produced different items; the experiment is not repeatable"
    c = build_examples(make_docs(), FakeTok(), 15, seed=100)
    assert a != c, "different seeds produced identical items; the seed is ignored"


# --------------------------------------------- the verdict must not repeat M17's error
def test_verdict_uses_relevant_vs_unrelated_not_constant_filler():
    """The published report exists; its verdict must be based on the right comparison.

    This is the specific error caught while writing the M19 harness: a huge
    present-vs-constant-filler effect was about to be reported as context use.
    """
    p = ROOT / "docs/m19/M19_CONTEXT_EVALUATION.json"
    if not p.exists():
        pytest.skip("context evaluation not yet generated")
    d = json.loads(p.read_text())
    if d.get("verdict") == "DESIGN_INVALID":
        pytest.skip("design was invalid; no verdict to check")
    assert d.get("primary_comparison") == "present_vs_replaced"
    for c in d["checkpoints"]:
        assert "why_not_present_vs_removed" in c
        # A checkpoint may only be called USES_CONTEXT if the *replaced* CI is below zero.
        if c["verdict"] == "USES_CONTEXT":
            assert c["present_vs_replaced"]["ci95"][1] < 0
        # and it must not be USES_CONTEXT purely because present-vs-removed looked good
        if c["present_vs_removed"]["ci95"][1] < 0 and c["present_vs_replaced"]["ci95"][1] >= 0:
            assert c["verdict"] != "USES_CONTEXT", (
                "verdict credited a filler-improbability effect as context use")


def test_underpowered_checkpoints_are_flagged_not_credited():
    """M17 false negative: an untrained model's null result was read as 'no context use'."""
    p = ROOT / "docs/m19/M19_CONTEXT_EVALUATION.json"
    if not p.exists():
        pytest.skip("context evaluation not yet generated")
    d = json.loads(p.read_text())
    for c in d.get("checkpoints", []):
        if c["mean_loss"] > math.log(512) * 0.98:
            assert c["verdict"] == "UNDERPOWERED"
