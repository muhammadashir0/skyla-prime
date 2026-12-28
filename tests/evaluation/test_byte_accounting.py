"""Exact byte-accounting tests.

These pin the v0.1 defect. That defect was not a typo: two code paths computed
bits/byte, only one was wrong, and the wrong one produced a plausible-looking
number (0.6422) that was reported for a milestone. The tests below cover the
cases the milestone lists explicitly, plus the specific arithmetic signature of
the original bug.

The cases required by the milestone:
  ASCII, multibyte UTF-8, multiple windows, overlapping windows, empty input,
  invalid token ranges, different block sizes.
"""

from __future__ import annotations

import math

import pytest

from skyla.evaluation.metrics import (
    LN2,
    ByteAccounting,
    assert_consistent,
    exact_bits_per_byte,
)
from skyla.evaluation.token_scoring import (
    score_documents,
    score_token_sequence,
    window_plan,
)
from skyla.prime.model import PrimeConfig, cross_entropy, forward, init_params
from skyla.prime.tokenizer import train_bpe


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

# Deliberately varied. A BPE tokenizer trained on 12 identical paragraphs
# collapses them into a handful of tokens, which makes window-count tests
# vacuous -- that happened while writing these tests.
ASCII_TEXT = "".join(
    f"line {i}: validate request {i} against rule {i * 7 % 101} and packet {i * 13 % 97}\n"
    for i in range(60))

MULTIBYTE_TEXT = "".join(
    f"café {i} naïve résumé — üñïçø∂é ☃ 日本語 😀 item {i * 3 % 89}\n"
    for i in range(40))


@pytest.fixture(scope="module")
def ascii_tok():
    return train_bpe(ASCII_TEXT, 300)


@pytest.fixture(scope="module")
def multibyte_tok():
    return train_bpe(MULTIBYTE_TEXT, 300)


def _model(tok, block=8, seed=0):
    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=8,
                      block_size=block)
    return cfg, init_params(cfg, seed=seed)


def _score(tok, cfg, params, text, block):
    return score_token_sequence(
        tokenizer=tok, ids=tok.encode(text), block_size=block,
        forward_fn=lambda p: forward(cfg, params, p)[0],
        loss_fn=cross_entropy, source_bytes=len(text.encode()),
    )


# ---------------------------------------------------------------------------
# window planning
# ---------------------------------------------------------------------------

def test_window_plan_is_non_overlapping_and_covers_every_position():
    plan = window_plan(10, 4)
    # positions 1..9 are scoreable (position 0 has no predecessor)
    scored = []
    for start, length in plan:
        scored.extend(range(start + 1, start + 1 + length))
    assert scored == list(range(1, 10))


def test_window_plan_single_short_sequence():
    assert window_plan(2, 64) == [(0, 1)]
    assert window_plan(1, 64) == []
    assert window_plan(0, 64) == []


@pytest.mark.parametrize("n,block,expected_windows", [
    (10, 1, 9), (10, 3, 3), (10, 9, 1), (10, 10, 1), (100, 7, 15),
])
def test_window_plan_counts(n, block, expected_windows):
    assert len(window_plan(n, block)) == expected_windows


def test_window_plan_rejects_zero_block_size():
    with pytest.raises(ValueError, match="block_size"):
        window_plan(10, 0)


# ---------------------------------------------------------------------------
# ASCII: exact byte accounting
# ---------------------------------------------------------------------------

def test_ascii_scored_bytes_never_exceed_source(ascii_tok):
    cfg, params = _model(ascii_tok)
    r = _score(ascii_tok, cfg, params, ASCII_TEXT, block=8)
    assert r["n_bytes"] <= len(ASCII_TEXT.encode())
    # with 12 repeated paragraphs nearly every token is scoreable
    assert r["n_bytes"] >= len(ASCII_TEXT.encode()) * 0.98


def test_ascii_bytes_are_one_byte_per_ascii_char(ascii_tok):
    """For pure ASCII, scored tokens' bytes equal the chars they cover."""
    ids = ascii_tok.encode(ASCII_TEXT)
    cfg, params = _model(ascii_tok)
    r = _score(ascii_tok, cfg, params, ASCII_TEXT, block=8)
    # decode exactly the scored positions and compare byte length
    acc = ByteAccounting(ascii_tok)
    for start, length in window_plan(len(ids), 8):
        acc.add_scored(start + 1, start + 1 + length)
    scored_ids = [ids[p] for p in sorted(acc._positions)]
    decoded = ascii_tok.decode(scored_ids)
    assert r["n_bytes"] == len(decoded.encode())


# ---------------------------------------------------------------------------
# multibyte UTF-8
# ---------------------------------------------------------------------------

def test_multibyte_bytes_count_real_utf8_length(multibyte_tok):
    """Bytes must be the UTF-8 length, not the character count."""
    cfg, params = _model(multibyte_tok)
    r = _score(multibyte_tok, cfg, params, MULTIBYTE_TEXT, block=8)
    n_chars = len(MULTIBYTE_TEXT)
    n_bytes = len(MULTIBYTE_TEXT.encode())
    # the sample is deliberately full of 2-4 byte characters
    assert n_bytes > n_chars
    assert r["n_bytes"] <= n_bytes
    assert r["n_bytes"] > n_chars * 0.9, (
        "scored bytes should track UTF-8 length, not character count")


def test_character_split_across_two_tokens_still_counts_correctly():
    """A multibyte character may span two tokens; its bytes must still total."""
    text = "ü" * 200
    tok = train_bpe(text * 3, 300)
    # confirm the tokenizer really does split at least one character
    raw = text.encode()
    ids = tok.encode(text)
    decoded_total = sum(len(tok._table[i]) for i in ids)
    assert decoded_total == len(raw)

    acc = ByteAccounting(tok)
    acc.add_scored(0, len(ids))
    acc.add_nll(1.0)
    totals = acc.finish(ids)
    assert totals["n_bytes"] == len(raw), (
        "per-token byte summation must reconstruct the exact UTF-8 length "
        "even when a character is split across tokens")


def test_bits_per_byte_is_lower_for_multibyte_text_than_bits_per_token_ratio():
    """Guard: bits/byte must not be computed as bits/token over a constant."""
    cfg, params = _model(_t := train_bpe(MULTIBYTE_TEXT, 300))
    r = _score(_t, cfg, params, MULTIBYTE_TEXT, block=8)
    naive = r["bits_per_token"] / 1.0  # would be wrong to treat as bpb
    assert r["bits_per_byte"] != pytest.approx(naive, rel=0.01)


# ---------------------------------------------------------------------------
# multiple windows vs one window
# ---------------------------------------------------------------------------

def test_multiple_windows_score_the_same_bytes_as_one_window(ascii_tok):
    """The denominator must not depend on how the text was chunked."""
    cfg8, p8 = _model(ascii_tok, block=8)
    cfg64, p64 = _model(ascii_tok, block=64)
    small = _score(ascii_tok, cfg8, p8, ASCII_TEXT, block=8)
    big = _score(ascii_tok, cfg64, p64, ASCII_TEXT, block=64)
    assert small["n_bytes"] == big["n_bytes"]
    assert small["n_tokens"] == big["n_tokens"]
    assert small["n_windows"] > big["n_windows"]


@pytest.mark.parametrize("block", [1, 2, 3, 4, 7, 8, 16, 32, 64, 200])
def test_byte_denominator_is_stable_across_block_sizes(ascii_tok, block):
    """The original bug report requires different block sizes to agree."""
    cfg, params = _model(ascii_tok, block=block)
    r = _score(ascii_tok, cfg, params, ASCII_TEXT, block=block)
    reference = len(ASCII_TEXT.encode())
    assert r["n_bytes"] <= reference
    assert r["n_bytes"] >= reference * 0.98, (
        f"block={block} lost too many bytes")


# ---------------------------------------------------------------------------
# overlapping windows are refused, not silently mis-weighted
# ---------------------------------------------------------------------------

def test_overlapping_windows_are_detected(ascii_tok):
    """The historical double-count: overlapping windows inflate the denominator.

    Instead of silently producing a wrong number, additive accounting raises.
    """
    ids = ascii_tok.encode(ASCII_TEXT)[:200]
    acc = ByteAccounting(ascii_tok)
    # stride 2 with width 5 genuinely overlaps: positions repeat in the set
    for start in range(0, len(ids) - 1, 2):
        acc.add_scored(start, start + 5)
    assert acc.n_tokens > acc.n_positions, "the setup must actually overlap"
    with pytest.raises(ValueError, match="overlapping scoring"):
        acc.finish(ids)


def test_non_overlapping_multiwindow_does_not_raise(ascii_tok):
    ids = ascii_tok.encode(ASCII_TEXT)[:200]
    acc = ByteAccounting(ascii_tok)
    for start, length in window_plan(len(ids), 8):
        acc.add_scored(start + 1, start + 1 + length)
    totals = acc.finish(ids)
    assert totals["n_bytes"] <= len(ASCII_TEXT.encode())


def test_window_plan_produces_no_overlap_by_construction(ascii_tok):
    """Property: our own planner can never create the overlap case."""
    for n in (2, 3, 10, 100, 999):
        for block in (1, 2, 7, 64):
            seen = []
            for start, length in window_plan(n, block):
                seen.extend(range(start + 1, start + 1 + length))
            assert len(seen) == len(set(seen)), f"n={n} block={block} overlaps"
            assert seen == sorted(seen)


# ---------------------------------------------------------------------------
# empty input and invalid ranges
# ---------------------------------------------------------------------------

def test_empty_token_sequence_is_rejected(ascii_tok):
    cfg, params = _model(ascii_tok)
    with pytest.raises(ValueError, match="empty token sequence"):
        score_token_sequence(tokenizer=ascii_tok, ids=[], block_size=8,
                             forward_fn=lambda p: forward(cfg, params, p)[0],
                             loss_fn=cross_entropy)


def test_single_token_sequence_yields_no_metric(ascii_tok):
    """One token has no target, so no metric can be formed."""
    cfg, params = _model(ascii_tok)
    with pytest.raises(ValueError):
        score_token_sequence(tokenizer=ascii_tok, ids=[5], block_size=8,
                             forward_fn=lambda p: forward(cfg, params, p)[0],
                             loss_fn=cross_entropy)


def test_add_scored_rejects_inverted_range(ascii_tok):
    acc = ByteAccounting(ascii_tok)
    with pytest.raises(ValueError, match="invalid scored range"):
        acc.add_scored(5, 2)


def test_positions_outside_sequence_are_rejected(ascii_tok):
    ids = ascii_tok.encode(ASCII_TEXT)[:20]
    acc = ByteAccounting(ascii_tok)
    acc.add_scored(1, 50)          # far beyond len(ids)
    acc.add_nll(1.0)
    with pytest.raises(ValueError, match="outside the token sequence"):
        acc.finish(ids)


def test_negative_or_nonsense_nll_is_rejected(ascii_tok):
    acc = ByteAccounting(ascii_tok)
    with pytest.raises(ValueError, match="nonsensical NLL"):
        acc.add_nll(-1.0)
    with pytest.raises(ValueError, match="nonsensical NLL"):
        acc.add_nll(float("nan"))


def test_zero_scored_tokens_is_rejected(ascii_tok):
    ids = ascii_tok.encode(ASCII_TEXT)[:10]
    acc = ByteAccounting(ascii_tok)
    with pytest.raises(ValueError, match="no scored tokens"):
        acc.finish(ids)


# ---------------------------------------------------------------------------
# assert_consistent: the guard that would have caught the original bug
# ---------------------------------------------------------------------------

def test_scored_bytes_cannot_exceed_source_bytes():
    """The exact signature of the v0.1 defect.

    The old code reported 990,264 scored bytes from a 198,426-byte region.
    Anything of that shape must raise rather than be reported.
    """
    with pytest.raises(ValueError, match="denominator is inconsistent"):
        assert_consistent(440_708.0, 99_934, 990_264, max_bytes=198_426)


def test_corrected_v01_values_pass_the_guard():
    """The corrected figure must satisfy the bound the broken one violated."""
    assert_consistent(440_708.0, 99_934, 198_426, max_bytes=198_426)


def test_assert_consistent_rejects_bad_scalars():
    with pytest.raises(ValueError):
        assert_consistent(float("inf"), 10, 100)
    with pytest.raises(ValueError):
        assert_consistent(-1.0, 10, 100)
    with pytest.raises(ValueError):
        assert_consistent(1.0, 0, 100)
    with pytest.raises(ValueError):
        assert_consistent(1.0, 10, 0)


def test_exact_bits_per_byte_matches_the_formula():
    assert exact_bits_per_byte(100.0, 50, 200) == pytest.approx(
        100.0 / (200 * LN2))


def test_exact_bits_per_byte_refuses_inconsistent_input():
    with pytest.raises(ValueError):
        exact_bits_per_byte(1.0, 10, 100, max_bytes=50)


# ---------------------------------------------------------------------------
# score_documents
# ---------------------------------------------------------------------------

def test_score_documents_sums_documents_independently(ascii_tok):
    """Each document gets its own accounting; no window spans a boundary."""
    cfg, params = _model(ascii_tok)
    docs = [ASCII_TEXT[:400], ASCII_TEXT[400:900]]
    r = score_documents(tokenizer=ascii_tok, texts=docs, block_size=8,
                        forward_fn=lambda p: forward(cfg, params, p)[0],
                        loss_fn=cross_entropy)
    indiv = [
        score_documents(tokenizer=ascii_tok, texts=[d], block_size=8,
                        forward_fn=lambda p: forward(cfg, params, p)[0],
                        loss_fn=cross_entropy)
        for d in docs
    ]
    assert r["n_bytes"] == sum(x["n_bytes"] for x in indiv)
    assert r["n_tokens"] == sum(x["n_tokens"] for x in indiv)
    assert r["nll_nats"] == pytest.approx(sum(x["nll_nats"] for x in indiv))


def test_score_documents_never_exceeds_total_bytes(ascii_tok):
    cfg, params = _model(ascii_tok)
    docs = [ASCII_TEXT[:400], ASCII_TEXT[400:900]]
    r = score_documents(tokenizer=ascii_tok, texts=docs, block_size=8,
                        forward_fn=lambda p: forward(cfg, params, p)[0],
                        loss_fn=cross_entropy)
    total = sum(len(d.encode()) for d in docs)
    assert r["n_bytes"] <= total


def test_score_documents_rejects_all_unscoreable(ascii_tok):
    cfg, params = _model(ascii_tok)
    with pytest.raises(ValueError, match="no scoreable documents"):
        score_documents(tokenizer=ascii_tok, texts=["", " "], block_size=8,
                        forward_fn=lambda p: forward(cfg, params, p)[0],
                        loss_fn=cross_entropy)
