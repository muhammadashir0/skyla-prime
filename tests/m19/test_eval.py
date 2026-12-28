"""Regression tests for the M19 evaluation instrument.

These pin the properties that make `tools/m19_eval.py` trustworthy. The M18 instrument
failed on all of them, and each test here would fail against that instrument.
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

from tools.m19_eval import V, Bigram, _verdict, model_bits_of  # noqa: E402


# ----------------------------------------------------------------- the estimator
class CountingModel:
    """Records the exact token positions the harness asks about."""

    def __init__(self):
        self.seen: list[int] = []

    def forward(self, tokens, targets=None, want_logits=False):
        self.seen.extend(targets)
        return 0.0                      # zero nats: isolate the coverage question


def test_scoring_covers_every_token_exactly_once():
    """No sampling. Every held-out token must be scored once and only once.

    M18 drew 24 windows from a population of thousands, which is why its verdict depended
    on a seed. Full coverage is the property that removes sampling error entirely.
    """
    ids = list(range(1000))
    m = CountingModel()
    bits, n = model_bits_of(m, ids, ctx=128)
    assert n == len(m.seen), "the reported token count disagrees with what was scored"
    # Reproduce the harness's own loop independently: windows start at 0, 128, 256, ...
    # and each window ids[st:st+129] scores targets ids[st+1:st+129]. The union must be
    # the whole sequence minus one token per window start.
    expected = []
    for st in range(0, len(ids) - 1, 128):
        w = ids[st:st + 129]
        if len(w) < 2:
            break
        expected.extend(w[1:])
    assert m.seen == expected, "tokens were double-counted, skipped, or reordered"
    assert len(set(m.seen)) == len(m.seen), "a token was scored more than once"


def test_scoring_is_deterministic():
    ids = list(range(500))
    a, b = CountingModel(), CountingModel()
    model_bits_of(a, ids, ctx=64)
    model_bits_of(b, ids, ctx=64)
    assert a.seen == b.seen


def test_last_token_is_scored():
    """A trailing partial window must still be scored, or the tail of every document is
    silently excluded - which biases toward whatever the model happens to do well on."""
    ids = list(range(200))
    m = CountingModel()
    model_bits_of(m, ids, ctx=128)
    assert ids[-1] in m.seen, "the final token was never scored"


def test_bits_do_not_drift_from_nats():
    """The nats->bits conversion must happen once, at the end."""
    class Uniform:
        def forward(self, tokens, targets=None, want_logits=False):
            return math.log(V)          # uniform over the vocab, in nats

    ids = list(range(300))
    bits, n = model_bits_of(Uniform(), ids, ctx=128)
    assert abs(bits / n - math.log2(V)) < 1e-9


# ----------------------------------------------------------------- the baseline
def test_bigram_is_add_one_renormalised():
    """The bigram must be a real distribution: add-1 over the full vocab, renormalised.

    An earlier baseline was computed without renormalisation, which made it look worse
    than it is and inflated the model's apparent advantage.
    """
    ids = [1, 2, 3, 1, 2, 4, 1, 2, 3] * 40
    b = Bigram(ids)
    for a in {1, 2, 3, 4}:
        denom, z = b._ctx(a)
        # probability mass over the vocab, computed the same way bits_of does
        total = sum((b.c[(a, t)] + 1) / denom / z for t in range(V))
        assert abs(total - 1.0) < 1e-9, f"context {a} sums to {total}, not 1"


def test_bigram_bits_match_a_brute_force_entropy():
    """Independent re-derivation of the bigram's bits/token on a tiny sequence."""
    ids = [1, 2, 1, 2, 1, 3, 1, 2] * 30
    b = Bigram(ids)
    counts, ctx_counts = {}, {}
    for x, y in zip(ids, ids[1:]):
        counts[(x, y)] = counts.get((x, y), 0) + 1
        ctx_counts[x] = ctx_counts.get(x, 0) + 1
    total, n = 0.0, 0
    for x, y in zip(ids, ids[1:]):
        p = (counts.get((x, y), 0) + 1) / (ctx_counts[x] + V)
        total += -math.log2(p)
        n += 1
    expected = total / n
    got = b.bits_of(ids)[0] / b.bits_of(ids)[1]
    assert abs(got - expected) < 1e-9, f"{got} != {expected}"


def test_unseen_context_falls_back_to_uniform():
    """An unseen context must still assign finite, non-degenerate probability.

    A baseline that scored unseen contexts at certainty would give the model a large
    artificial win on rare text.
    """
    b = Bigram([1, 1, 1, 1])
    bits, n = b.bits_of([31, 2])       # context 31 never seen, pair never seen
    assert abs(bits / n - math.log2(V)) < 1e-9, "unseen context should be uniform under add-1"


# --------------------------------------------------------------------- verdicts
def test_verdicts_are_mutually_exclusive_and_interval_driven():
    """A verdict must be a function of the interval, not of which side of zero the point
    estimate happens to fall on."""
    assert _verdict({"ci95": [0.1, 0.9]}) == "MODEL_WINS"
    assert _verdict({"ci95": [-0.9, -0.1]}) == "BASELINE_WINS"
    assert _verdict({"ci95": [-0.05, 0.15]}) == "INDISTINGUISHABLE"
    # a positive point estimate with an interval spanning zero is NOT a win
    assert _verdict({"ci95": [-0.01, 0.25]}) == "INDISTINGUISHABLE"
    assert _verdict(None) == "NO_DATA"


# ------------------------------------------------------- the published artifact
def test_published_baseline_is_internally_consistent():
    p = ROOT / "docs/m19/eval_baseline.json"
    if not p.exists():
        pytest.skip("baseline not generated")
    d = json.loads(p.read_text())
    for part in ("in_distribution", "out_of_distribution", "test_in_distribution"):
        x = d[part]
        assert abs((x["bigram_bpb"] - x["model_bpb"]) - x["delta_bits"]) < 2e-3
        lo, hi = x["bootstrap"]["ci95"]
        assert lo <= x["delta_bits"] <= hi
        if x["verdict"] == "MODEL_WINS":
            assert lo > 0
        if x["verdict"] == "BASELINE_WINS":
            assert hi < 0


def test_published_per_source_reports_the_losing_source():
    """§10: a losing source may not be hidden behind an aggregate."""
    p = ROOT / "docs/m19/eval_baseline.json"
    if not p.exists():
        pytest.skip("baseline not generated")
    d = json.loads(p.read_text())
    src = d["in_distribution"]["by_source"]
    assert src, "no per-source breakdown"
    deltas = {k: v.get("delta", v.get("delta_bits")) for k, v in src.items()}
    assert any(v is not None for v in deltas.values())
    # dialogue losing at the M17 checkpoint is a published finding; the file must show it
    assert src["src7-dialogue-corpus"]["delta"] < 0, (
        "the M17 checkpoint loses to the bigram on dialogue; a file that does not show "
        "this is hiding it")
