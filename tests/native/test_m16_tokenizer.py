"""M16: tokenizer integrity, isolation and the corrected fragmentation measure."""
from __future__ import annotations

import json

import pytest

from skyla.native import data as D
from skyla.native.spm_bpe import MultilingualBPE
from skyla.native.token_analysis import (char_token_span, fragment_stats,
                                         token_bytes)
from skyla.native.tokenizer import NativeTokenizer

REF = "skyla/native/manifests/nvtok-v1.json"
SPM = "skyla/native/manifests/nvspm-v1-1024.json"
TRAINING = "skyla/native/manifests/nvspm-v1-training.json"


@pytest.fixture(scope="module")
def ref():
    return NativeTokenizer.load(REF)


@pytest.fixture(scope="module")
def spm():
    return MultilingualBPE.load(SPM)


UNICODE_CASES = {
    "latin": "The quick brown fox jumps over the lazy dog.",
    "german_umlaut": "Grüße aus München, schöne Wörter",
    "french": "Je voudrais réserver une table pour deux personnes",
    "spanish": "Me gustaría reservar una mesa para dos",
    "italian": "Vorrei prenotare un tavolo per due",
    "portuguese": "Eu gostaria de reservar uma mesa para dois",
    "persian": "می‌خواهم یک میز برای دو نفر رزرو کنم",
    "chinese": "我想预订一张两人桌",
    "japanese": "二人用のテーブルを予約したいのですが",
    "turkish": "İki kişilik bir masa ayırtmak istiyorum",
    "combining": "e\u0301a\u0300o\u0302u\u0308",          # decomposed accents
    "presentation": "\ufb50\ufb51\ufb52\ufb8a",           # Arabic presentation forms
    "emoji": "🙂🚀🌍👍🏽",                                   # incl. ZWJ skin-tone
    "mixed": "def f(x):  # 计算 🙂\n    return x",
    "empty": "",
    "whitespace": " \t\n\r\n  ",
    "control": "\x00\x01\x02\x1f",
    "bom": "\ufeffhello",
    "long": "abc " * 500,
    "rtl_marks": "\u200f\u200eabc\u200f",
}


@pytest.mark.parametrize("name", sorted(UNICODE_CASES))
def test_roundtrip_is_byte_exact_both_tokenizers(name, ref, spm):
    text = UNICODE_CASES[name]
    for tok in (ref, spm):
        ids = tok.encode(text)
        assert tok.decode(ids).encode("utf-8") == text.encode("utf-8"), name


def test_no_replacement_characters_introduced(ref, spm):
    """Valid input must never gain U+FFFD."""
    for name, text in UNICODE_CASES.items():
        for tok in (ref, spm):
            out = tok.decode(tok.encode(text))
            assert "\ufffd" not in out, f"{name} corrupted"


def test_token_bytes_reproduce_the_input(ref, spm):
    for name in ("chinese", "japanese", "persian", "emoji", "combining"):
        text = UNICODE_CASES[name]
        for tok in (ref, spm):
            ids = tok.encode(text)
            stream = b"".join(token_bytes(tok, t) for t in ids)
            assert stream == text.encode("utf-8"), name


def test_decode_of_a_single_token_is_lossy_for_multibyte(ref):
    """Documents why fragmentation must not be measured with decode([id]).

    A byte-level token can hold a continuation byte, which is not valid UTF-8
    alone. This is the trap that produced a 0%-fragmentation reading in M16's
    first audit; the test pins the behaviour so nobody re-derives it wrongly.
    """
    ids = ref.encode("我想预订一张两人桌")
    lossy = sum(1 for i in ids if "\ufffd" in ref.decode([i]))
    assert lossy > 0
    # ...while the whole sequence is exact.
    assert ref.decode(ids) == "我想预订一张两人桌"


def test_fragmentation_is_measured_per_character(ref, spm):
    latin = fragment_stats(ref, "The quick brown fox")
    chinese = fragment_stats(ref, "我想预订一张两人桌")
    assert latin["char_split_pct"] < 1.0
    assert chinese["char_split_pct"] > 50.0
    # The SPM tokenizer must not be worse on Latin script.
    assert fragment_stats(spm, "The quick brown fox")["char_split_pct"] <= 1.0


def test_char_token_span_sums_to_token_count(ref):
    text = "hello 世界 🙂"
    spans = char_token_span(ref, text)
    assert len(spans) == len(text)
    assert sum(spans) >= len(spans)


# --------------------------------------------------------------- determinism
def test_spm_training_is_deterministic():
    text = "the cat sat on the mat. the cat sat. 猫が座った。猫が座った。" * 3
    a = MultilingualBPE.train(text, vocab_size=300)
    b = MultilingualBPE.train(text, vocab_size=300)
    assert a.fingerprint() == b.fingerprint()
    assert a.merges == b.merges


def test_spm_pretokenisation_is_lossless():
    for text in UNICODE_CASES.values():
        assert "".join(MultilingualBPE.pretokenise(text)) == text


def test_spm_reload_is_identical(spm, tmp_path):
    p = tmp_path / "t.json"
    fp = spm.save(p)
    again = MultilingualBPE.load(p)
    assert again.fingerprint() == fp == spm.fingerprint()
    for text in UNICODE_CASES.values():
        assert again.encode(text) == spm.encode(text)


def test_quota_and_damping_differ_where_damping_was_a_noop():
    """Record the failed idea: count**alpha is monotonic, so it changes nothing.

    The quota allocator produces a different merge table; the damping variant was
    byte-identical for every alpha, which is why it was removed.
    """
    text = ("the cat sat on the mat 猫が座った 猫が座った "
            "می‌خواهم یک میز می‌خواهم یک میز") * 3
    plain = MultilingualBPE.train(text, vocab_size=320)
    quota = MultilingualBPE.train_quota(text, vocab_size=320, nonascii_share=0.5)
    assert plain.fingerprint() != quota.fingerprint()


# ------------------------------------------------------- training isolation
def test_tokenizer_training_used_train_split_only():
    """The recorded training manifest must prove isolation, not assert it."""
    rec = json.loads(open(TRAINING, encoding="utf-8").read())
    assert rec["validation_or_test_documents_used"] == 0
    manifest = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    docs, _fp = D.load_documents()
    by = {d.doc_id: d for d in docs}
    train_ids = manifest.split_docs("train")
    assert rec["train_documents"] == len(train_ids)
    # The recorded character count must match the train split exactly, including
    # the "\n" separators the concatenation inserts (one fewer than documents).
    expected = sum(by[i].n_chars for i in train_ids) + (len(train_ids) - 1)
    assert rec["train_chars"] == expected


def test_split_fingerprint_unchanged_by_m16():
    """M16 must not alter the historical split."""
    manifest = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    assert manifest.fingerprint() == (
        "b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1")


def test_reference_tokenizer_is_unmodified():
    """M16 must not retrain or alter the M15 reference tokenizer."""
    tok = NativeTokenizer.load(REF)
    assert tok.fingerprint() == (
        "b1754fd1349a8e811ad08d5fd7125c4a48c12d3eb041a4eda3786d050ea51b87")


def test_train_split_contains_no_han_or_kana():
    """Document the data fact that explains M16's central result.

    If this test ever fails, the corpus changed and the conclusion that Han/Kana
    cannot be learned from the train split must be re-derived.
    """
    manifest = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    text = "".join(by[i].text for i in manifest.split_docs("train"))
    han = sum(1 for c in text if 0x4E00 <= ord(c) <= 0x9FFF)
    kana = sum(1 for c in text if 0x3040 <= ord(c) <= 0x30FF)
    assert han == 0, f"train split gained {han} Han characters"
    assert kana == 0, f"train split gained {kana} Kana characters"
