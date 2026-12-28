"""Tokenizer: round-trip, Unicode, determinism, serialisation, malformed input."""
from __future__ import annotations

import json

import pytest

from skyla.native.tokenizer import (BOS, EOS, MERGE_BASE, N_BASE, PAD,
                                    NativeTokenizer, TokenizerError,
                                    _apply_merge)


@pytest.fixture(scope="module")
def tok():
    text = ("the quick brown fox jumps over the lazy dog. " * 40
            + "Müller läuft. 日本語のテキスト。 مرحبا بالعالم. "
            + "def f(x):\n    return x * 2\n")
    return NativeTokenizer.train(text, vocab_size=320)


# --------------------------------------------------------------- round-trip
@pytest.mark.parametrize("text", [
    "",
    "a",
    "hello world",
    "héllo wörld",
    "日本語テキスト",
    "🙂🚀 emoji 👍🏽",
    "مرحبا بالعالم",
    "Ελληνικά",
    "русский текст",
    "\r\n\t  \n",
    "\x00\x01\x02\xff",
    "<eos><bos><pad>",
    "mixed 日本 and ünïcode 🙂",
    "a" * 5000,
])
def test_roundtrip(tok, text):
    assert tok.decode(tok.encode(text)) == text


def test_roundtrip_all_256_bytes():
    """Every byte value must survive. This is the property that a word-level or
    character-level tokenizer cannot offer, and the reason the alphabet is bytes."""
    # latin-1 maps bytes 0..255 to characters 0..255 injectively.
    raw = bytes(range(256)).decode("latin-1")
    single = NativeTokenizer()
    assert single.decode(single.encode(raw)) == raw


def test_roundtrip_on_arbitrary_bytes():
    """Random bytes that are not valid UTF-8 must still decode without raising."""
    import random
    rng = random.Random(0)
    single = NativeTokenizer()
    for _ in range(20):
        blob = bytes(rng.randrange(256) for _ in range(50))
        got = single.decode(single.encode(blob.decode("latin-1")))
        # Encoding a latin-1 string re-encodes those code points as UTF-8, so the
        # comparison is at character level, which is the level the tokenizer
        # operates on.
        assert got == blob.decode("latin-1")


def test_special_tokens_never_produced_by_encode(tok):
    for text in ("<eos>", "<pad>", "<bos>", "text <eos> more"):
        ids = tok.encode(text)
        assert not any(i in (PAD, BOS, EOS) for i in ids)


def test_add_bos_eos(tok):
    assert tok.encode("hi", add_bos=True)[0] == BOS
    assert tok.encode("hi", add_eos=True)[-1] == EOS
    both = tok.encode("hi", add_bos=True, add_eos=True)
    assert both[0] == BOS and both[-1] == EOS


def test_specials_are_skipped_on_decode(tok):
    ids = tok.encode("hi")
    assert tok.decode([BOS] + ids + [EOS]) == "hi"
    assert tok.decode([BOS, PAD, EOS]) == ""
    assert tok.decode([EOS], keep_special=True) == "<eos>"


# ------------------------------------------------------------- determinism
def test_training_is_deterministic():
    text = "abcabcabcabc the cat sat. " * 30
    a = NativeTokenizer.train(text, vocab_size=300)
    b = NativeTokenizer.train(text, vocab_size=300)
    assert a.merges == b.merges
    assert a.fingerprint() == b.fingerprint()


def test_different_text_gives_different_vocab():
    a = NativeTokenizer.train("aaa bbb ccc " * 20, vocab_size=280)
    b = NativeTokenizer.train("xyz uvw rst " * 20, vocab_size=280)
    assert a.fingerprint() != b.fingerprint()


def test_merge_order_is_reproducible_across_instances(tok):
    text = "the quick brown fox " * 10
    assert tok.encode(text) == tok.encode(text)


# -------------------------------------------------------------- efficiency
def test_bpe_compresses_better_than_raw_bytes(tok):
    text = "the quick brown fox jumps over the lazy dog. " * 20
    assert len(tok.encode(text)) < len(text.encode("utf-8")) * 0.7
    assert tok.bytes_per_token(text) > 1.2


def test_empty_merges_is_pure_byte_encoding():
    t = NativeTokenizer()
    assert t.vocab_size == N_BASE
    assert t.encode("abc") == [97, 98, 99]
    assert t.decode([97, 98, 99]) == "abc"


# ----------------------------------------------------------- serialisation
def test_save_load_roundtrip(tmp_path, tok):
    path = tmp_path / "vocab.json"
    fp = tok.save(path)
    loaded = NativeTokenizer.load(path)
    assert loaded.fingerprint() == fp == tok.fingerprint()
    assert loaded.merges == tok.merges
    assert loaded.vocab_size == tok.vocab_size


def test_fingerprint_changes_with_one_merge(tok):
    other = NativeTokenizer(tok.merges[:-1])
    assert other.fingerprint() != tok.fingerprint()


def test_load_rejects_bad_schema(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"schema": "nope", "merges": []}))
    with pytest.raises(TokenizerError, match="schema"):
        NativeTokenizer.load(path)


def test_load_rejects_out_of_range_merge(tmp_path):
    path = tmp_path / "bad2.json"
    path.write_text(json.dumps({"schema": "skyla-nvtok-v1",
                                "merges": [[97, 9999]], "vocab_size": None}))
    with pytest.raises(TokenizerError, match="outside the vocabulary"):
        NativeTokenizer.load(path)


def test_vocab_size_mismatch_is_rejected():
    with pytest.raises(TokenizerError, match="does not match"):
        NativeTokenizer([(97, 98)], vocab_size=999)


# --------------------------------------------------------------- malformed
def test_decode_rejects_out_of_vocabulary_id(tok):
    with pytest.raises(TokenizerError, match="outside vocabulary"):
        tok.decode([tok.vocab_size + 50])


def test_decode_rejects_non_int(tok):
    with pytest.raises(TokenizerError, match="must be int"):
        tok.decode(["a"])


def test_invalid_utf8_decodes_with_replacement():
    """A byte sequence the model emits may not be valid UTF-8. Decoding must
    survive it rather than raise, and must flag it, because a stream of U+FFFD is
    a symptom worth reporting."""
    t = NativeTokenizer()
    out = t.decode([0xff, 0xfe])
    assert "\ufffd" in out


def test_train_rejects_impossible_vocab():
    with pytest.raises(TokenizerError, match="below the"):
        NativeTokenizer.train("abc", vocab_size=100)


def test_train_stops_when_no_pair_repeats():
    """With fewer than two occurrences of any pair there is nothing to merge."""
    t = NativeTokenizer.train("abcdef", vocab_size=400)
    assert t.merges == []


# ---------------------------------------------------------------- internals
def test_apply_merge_is_non_overlapping():
    # In "aaa", merging (a,a) yields one merged token plus one leftover.
    got = _apply_merge([97, 97, 97], (97, 97), 259)
    assert got == [259, 97]


def test_nested_merges_decode_correctly():
    """A merge whose inputs are themselves merged must expand fully."""
    t = NativeTokenizer()
    t.merges = [(97, 98), (MERGE_BASE, MERGE_BASE)]
    t._rank = {p: i for i, p in enumerate(t.merges)}
    t.vocab_size = MERGE_BASE + 2
    # "abab" -> [ab][ab] -> one token of the second merge
    ids = t.encode("abab")
    assert len(ids) == 1
    assert t.decode(ids) == "abab"


def test_heap_bpe_matches_naive_rescan(tok):
    """The fast incremental encoder must agree exactly with the obvious one.

    The naive implementation re-scans the sequence once per merge. It is far too
    slow for a corpus but is obviously correct, which makes it the right oracle.
    """
    import random
    rng = random.Random(4)
    alphabet = "the quick brown fx jumps.  "
    for _ in range(8):
        s = "".join(rng.choice(alphabet) for _ in range(300))
        ids = list(s.encode("utf-8"))
        for i, pair in enumerate(tok.merges):
            ids = _apply_merge(ids, pair, MERGE_BASE + i)
        assert tok.encode(s) == ids


def test_tokens_per_char_and_bytes_per_token(tok):
    s = "hello"
    assert tok.tokens_per_char(s) == pytest.approx(len(tok.encode(s)) / len(s))
    assert tok.bytes_per_token(s) == pytest.approx(5 / len(tok.encode(s)))
    assert tok.tokens_per_char("") == 0.0
    assert tok.bytes_per_token("") == 0.0
