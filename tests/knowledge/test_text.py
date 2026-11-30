"""Normalization, tokenization, script detection."""
from __future__ import annotations

import pytest

from skyla.knowledge import text as T


def test_normalize_is_idempotent():
    for raw in ("a  b\n\n\n\nc", "  spaced  ", "Ünïcode\ttext", ""):
        once = T.normalize(raw)
        assert T.normalize(once) == once


def test_normalize_folds_typographic_variants():
    assert T.normalize("\u201cdon\u2019t\u201d") == '"don\'t"'
    assert T.normalize("a\u2014b") == "a-b"
    assert T.normalize("a\u00a0b") == "a b"


def test_normalize_removes_zero_width():
    assert T.normalize("he\u200bllo") == "hello"


def test_normalize_preserves_paragraph_break():
    # The chunker relies on this; collapsing it to one newline changes chunking.
    assert "\n\n" in T.normalize("one\n\n\ntwo")


def test_tokenize_keeps_hyphen_and_apostrophe_inside_words():
    terms = [t.term for t in T.tokenize("e-mail don't well-known")]
    assert terms == ["e-mail", "don't", "well-known"]


def test_tokenize_strips_outer_punctuation():
    assert [t.term for t in T.tokenize("(circle), [equal];")] == ["circle", "equal"]


def test_token_offsets_index_the_original_string():
    s = "CA is equal to AB"
    for tok in T.tokenize(s):
        assert s[tok.start:tok.end].lower() == tok.term


def test_dominant_script_latin():
    assert T.dominant_script("hello world") == "latin"


@pytest.mark.parametrize("sample,script", [
    ("สวัสดีครับ", "thai"),
    ("你好世界", "han"),
    ("こんにちは", "hiragana"),
    ("안녕하세요", "hangul"),
    ("мир", "cyrillic"),
    ("שלום", "hebrew"),
    ("سلام", "arabic"),
    ("नमस्ते", "devanagari"),
])
def test_dominant_script_detects_non_latin(sample, script):
    assert T.dominant_script(sample) == script


def test_dominant_script_returns_none_for_no_letters():
    assert T.dominant_script("123 456 !!!") is None


def test_needs_char_tokenization_only_for_unspaced_scripts():
    assert T.needs_char_tokenization("thai")
    assert T.needs_char_tokenization("han")
    assert not T.needs_char_tokenization("latin")
    assert not T.needs_char_tokenization("cyrillic")
    assert not T.needs_char_tokenization(None)


def test_terms_uses_bigrams_for_thai():
    got = T.terms("สวัสดี")
    assert len(got) == len("สวัสดี") - 1
    assert all(len(g) == 2 for g in got)


def test_terms_uses_words_for_english():
    assert T.terms("equilateral triangle") == ["equilateral", "triangle"]


def test_char_ngrams_ignore_punctuation():
    grams = [t.term for t in T.char_ngrams("你好，世界")]
    assert all("，" not in g for g in grams)
    assert "你好" in grams


def test_word_count_matches_tokenizer():
    assert T.word_count("one two three") == 3
    assert T.word_count("   ") == 0


def test_simplify_truncates_and_does_not_stem():
    # It is a truncation, not a stemmer: "running" must not become "run".
    assert T.simplify("running") == "running"
    assert T.simplify("x" * 100) == "x" * 40
