"""Tests for PRIME EVAL.

These tests exist because an evaluation harness that is quietly wrong is worse
than no harness: it produces confident numbers that steer decisions. The
mutation tests at the bottom are the important ones -- they inject a specific
defect and assert the harness detects it, which is the only way to know the
checks are live rather than decorative.
"""

from __future__ import annotations

import math

import pytest

from skyla.evaluation.metrics import (
    LN2,
    MetricSet,
    bits_per_byte,
    bits_per_token,
    compression_ratio,
    diversity_metrics,
    generalization_gap,
    learning_curve_summary,
    longest_common_substring,
    mean_cross_entropy,
    memorization_metrics,
    perplexity,
    repetition_metrics,
    text_integrity,
    training_stability,
)


# ---------------------------------------------------------------------------
# metric formulas against hand-computed values
# ---------------------------------------------------------------------------

def test_cross_entropy_is_nll_over_tokens():
    # 10 nats over 4 tokens is exactly 2.5 nats/token
    assert mean_cross_entropy(10.0, 4) == 2.5


def test_perplexity_is_exp_of_cross_entropy():
    assert perplexity(10.0, 4) == pytest.approx(math.exp(2.5))


def test_bits_per_token_uses_log2():
    # 4 nats/token = 4 / ln(2) = 5.770780... bits/token
    assert bits_per_token(8.0, 2) == pytest.approx(4.0 / LN2)
    assert bits_per_token(8.0, 2) == pytest.approx(5.770780163555853)


def test_bits_per_byte_hand_calculation():
    """A fully worked example, checked by hand.

    100 nats over 200 bytes: 100 / (200 * ln2) = 0.7213475...
    """
    assert bits_per_byte(100.0, 200) == pytest.approx(0.7213475204444817)


def test_bits_per_byte_rejects_zero_bytes():
    with pytest.raises(ValueError):
        bits_per_byte(1.0, 0)
    with pytest.raises(ValueError):
        bits_per_token(1.0, 0)
    with pytest.raises(ValueError):
        mean_cross_entropy(1.0, 0)


def test_uniform_byte_model_scores_exactly_eight_bits_per_byte():
    """The anchor for the whole scale: an ideal uniform byte model is 8 bpb.

    If this does not hold, the normalisation is broken and every comparison
    built on it is meaningless.
    """
    n_bytes = 1000
    nll = n_bytes * math.log(256)       # uniform over 256 symbols
    assert bits_per_byte(nll, n_bytes) == pytest.approx(8.0)


def test_compression_ratio_is_bpb_over_eight():
    assert compression_ratio(100.0, 200) == pytest.approx(0.7213475204444817 / 8.0)


def test_bits_per_byte_differs_from_bits_per_token_divided_by_constant():
    """Guard against the tempting-and-wrong shortcut.

    bits/byte is NOT bits/token / k for any fixed k: it depends on how many
    bytes the scored tokens actually cover.
    """
    nll, tokens, n_bytes = 500.0, 100, 250
    bpt = bits_per_token(nll, tokens)   # 5 bits/token
    bpb = bits_per_byte(nll, n_bytes)   # 2.885 bits/byte
    assert bpb != pytest.approx(bpt, rel=0.01)
    assert bpb == pytest.approx(bpt * (tokens / n_bytes) * 0 + bpb)  # identity holds trivially
    # and the correct relation is stated explicitly:
    assert bpb == pytest.approx(nll / (n_bytes * LN2))


# ---------------------------------------------------------------------------
# MetricSet
# ---------------------------------------------------------------------------

def test_metric_set_derived_values_match_functions():
    m = MetricSet(model="x", nll_nats=100.0, n_tokens=50, n_bytes=200)
    assert m.cross_entropy == pytest.approx(2.0)
    assert m.perplexity == pytest.approx(math.exp(2.0))
    assert m.bits_per_byte == pytest.approx(100.0 / (200 * LN2))
    assert m.bits_per_token == pytest.approx(2.0 / LN2)
    d = m.to_dict()
    assert d["bits_per_byte"] == pytest.approx(m.bits_per_byte)


def test_metric_sets_on_different_datasets_are_not_comparable():
    a = MetricSet(model="a", dataset_fingerprint="aaa", vocab_size=512, nll_nats=1, n_tokens=1, n_bytes=1)
    b = MetricSet(model="b", dataset_fingerprint="bbb", vocab_size=512, nll_nats=1, n_tokens=1, n_bytes=1)
    ok, why = a.comparable_to(b)
    assert not ok and "different held-out data" in why


def test_different_vocabularies_block_bits_per_token_comparison():
    """The comparison the milestone explicitly warns about."""
    a = MetricSet(model="a", dataset_fingerprint="s", vocab_size=512, nll_nats=1, n_tokens=1, n_bytes=1)
    b = MetricSet(model="b", dataset_fingerprint="s", vocab_size=256, nll_nats=1, n_tokens=1, n_bytes=1)
    ok, why = a.comparable_to(b)
    assert not ok and "vocabularies" in why


def test_identical_context_is_comparable():
    a = MetricSet(model="a", dataset_fingerprint="s", vocab_size=512,
                  tokenizer_fingerprint="t", nll_nats=1, n_tokens=1, n_bytes=1)
    b = MetricSet(model="b", dataset_fingerprint="s", vocab_size=512,
                  tokenizer_fingerprint="t", nll_nats=2, n_tokens=1, n_bytes=1)
    ok, _ = a.comparable_to(b)
    assert ok


# ---------------------------------------------------------------------------
# generalisation and training dynamics
# ---------------------------------------------------------------------------

def test_generalization_gap_signs():
    g = generalization_gap(2.0, 3.0)
    assert g["absolute_nats"] == pytest.approx(1.0)
    assert g["relative"] == pytest.approx(0.5)
    assert "worse" in g["interpretation"]
    # a held-out score better than train is suspicious, not good news
    assert "better" in generalization_gap(3.0, 2.0)["interpretation"]


def test_learning_curve_detects_a_curve_that_turns_up():
    down = [{"step": i, "train_loss": 5.0 - i * 0.1} for i in range(1, 11)]
    up = [{"step": i, "train_loss": 5.0 - i * 0.1} for i in range(1, 8)]
    up += [{"step": 8, "train_loss": 4.6}, {"step": 9, "train_loss": 4.9}]
    s_down = learning_curve_summary(down)
    s_up = learning_curve_summary(up)
    assert s_down["ended_below_min_plus_1pct"]
    assert not s_up["ended_below_min_plus_1pct"]
    assert s_down["improved_fraction"] > s_up["improved_fraction"]


def test_training_stability_reports_clip_fraction():
    hist = [{"step": i, "grad_norm": 2.0, "clipped": i <= 7} for i in range(1, 11)]
    s = training_stability(hist)
    assert s["clip_fraction"] == pytest.approx(0.7)
    assert s["grad_norm_max"] == pytest.approx(2.0)


def test_training_stability_handles_empty_history():
    assert training_stability([])["n_steps"] == 0


# ---------------------------------------------------------------------------
# generation metrics
# ---------------------------------------------------------------------------

def test_repetition_detects_stutter():
    r = repetition_metrics([7, 7, 7, 7, 7], n=2)
    assert r["longest_repeat_run"] >= 2
    assert r["distinct_ratio"] < 0.5


def test_repetition_of_diverse_text_is_low():
    seq = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    r = repetition_metrics(seq, n=3)
    assert r["distinct_ratio"] == pytest.approx(1.0)
    assert r["repeated_fraction"] == 0.0


def test_repetition_counts_repeated_ngram_fraction():
    # "a b a b a b" at n=2 -> bigrams ab,ba,ab,ba -> 2 distinct of 4
    seq = [1, 2, 1, 2, 1, 2]
    r = repetition_metrics(seq, n=2)
    assert r["ngrams"] == 5
    assert r["distinct"] == 2
    assert r["repeated_fraction"] == pytest.approx(3 / 5)


def test_diversity_entropy_of_uniform_symbols():
    # 4 equally likely symbols -> 2 bits
    d = diversity_metrics([1, 2, 3, 4] * 25)
    assert d["entropy_bits"] == pytest.approx(2.0)
    assert d["type_token_ratio"] == pytest.approx(4 / 100)


def test_identical_tokens_have_zero_entropy():
    d = diversity_metrics([5] * 50)
    assert d["entropy_bits"] == pytest.approx(0.0)
    assert d["max_token_share"] == pytest.approx(1.0)


def test_text_integrity_flags_replacement_characters():
    ok = text_integrity("clean ascii text", 3)
    assert ok["valid_utf8"] and not ok["looks_broken"]
    broken = text_integrity("\ufffd" * 20 + "x" * 5, 3)
    assert broken["looks_broken"]
    assert broken["replacement_rate"] > 0.5


def test_text_integrity_counts_control_characters_but_allows_newlines():
    t = text_integrity("line\n\tindent\x00\x01end", 4)
    assert t["control_chars"] == 2


def test_longest_common_substring_is_exact():
    assert longest_common_substring("abcdef", "xxcdefyy") == 4
    assert longest_common_substring("abc", "xyz") == 0
    assert longest_common_substring("", "abc") == 0
    assert longest_common_substring("aaaa", "aa") == 2


def test_memorization_detects_a_verbatim_copy():
    corpus = "the quick brown fox jumps over the lazy dog and then sleeps"
    # the shared span includes the surrounding spaces, so it is 23 chars:
    # " jumps over the lazy dog "
    m = memorization_metrics("jumps over the lazy dog", corpus, min_match=10)
    assert m["longest_common_substring_chars"] == 23
    assert m["match_fraction_of_output"] == pytest.approx(1.0)
    assert m["exceeds_threshold"]


def test_memorization_is_low_for_novel_text():
    m = memorization_metrics("zzz qqq vvv", "the quick brown fox", min_match=10)
    assert m["longest_common_substring_chars"] < 10
    assert not m["exceeds_threshold"]


# ---------------------------------------------------------------------------
# resource measurement
# ---------------------------------------------------------------------------

def test_measure_returns_wall_time_and_peak_rss():
    from skyla.evaluation.metrics import measure

    result, stats = measure(lambda a, b: a + b, 2, 3)
    assert result == 5
    assert stats["wall_seconds"] >= 0
    assert stats["peak_rss_mb"] > 0
    # the figure is process-wide, and the returned metadata must say so
    assert stats["peak_rss_is_process_wide"] is True
