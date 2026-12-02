"""Inference: determinism, knob behaviour, stop handling, failure diagnostics."""
from __future__ import annotations

import pytest

from skyla.native.generate import (diagnose, generate, generate_greedy,
                                   perplexity)
from skyla.native.model import NativeModel
from skyla.native.tokenizer import BOS, EOS, NativeTokenizer


@pytest.fixture(scope="module")
def tok():
    return NativeTokenizer.train("the cat sat on the mat. " * 40, vocab_size=300)


@pytest.fixture(scope="module")
def model():
    return NativeModel(vocab_size=300, d_model=16, n_layer=1, ctx=16, seed=2)


def test_greedy_is_deterministic(model, tok):
    a = generate_greedy(model, tok, "the cat", max_new_tokens=12)
    b = generate_greedy(model, tok, "the cat", max_new_tokens=12)
    assert a["text"] == b["text"]
    assert a["new_ids"] == b["new_ids"]


def test_seeded_sampling_is_reproducible(model, tok):
    a = generate(model, tok, "the", max_new_tokens=10, temperature=1.0, seed=7)
    b = generate(model, tok, "the", max_new_tokens=10, temperature=1.0, seed=7)
    assert a["new_ids"] == b["new_ids"]


def test_different_seeds_differ(model, tok):
    outs = {tuple(generate(model, tok, "the", max_new_tokens=10,
                           temperature=1.5, seed=s)["new_ids"])
            for s in range(6)}
    # With enough entropy different seeds must not all collapse to one sequence.
    assert len(outs) > 1


def test_max_new_tokens_is_respected(model, tok):
    r = generate(model, tok, "the", max_new_tokens=5, temperature=0.0)
    assert len(r["new_ids"]) <= 5


def test_zero_temperature_equals_greedy(model, tok):
    a = generate(model, tok, "the cat", max_new_tokens=8, temperature=0.0)
    b = generate_greedy(model, tok, "the cat", max_new_tokens=8)
    assert a["new_ids"] == b["new_ids"]


def test_top_k_one_equals_greedy(model, tok):
    a = generate(model, tok, "mat", max_new_tokens=8, temperature=1.0, top_k=1)
    b = generate_greedy(model, tok, "mat", max_new_tokens=8)
    assert a["new_ids"] == b["new_ids"]


def test_top_k_restricts_vocabulary(model, tok):
    """With top_k=2 every sampled token must be one of the two most likely."""
    prompt = "the cat"
    base = generate(model, tok, prompt, max_new_tokens=1, temperature=0.0)
    logits, _c = model.forward(tok.encode(prompt))
    top2 = set(sorted(range(len(logits[-1])),
                      key=lambda i: logits[-1][i], reverse=True)[:2])
    for seed in range(5):
        r = generate(model, tok, prompt, max_new_tokens=1, temperature=1.0,
                     top_k=2, seed=seed)
        assert set(r["new_ids"]) <= top2
    assert base["new_ids"][0] in top2


def test_never_emits_structural_tokens(model, tok):
    for seed in range(4):
        r = generate(model, tok, "the", max_new_tokens=25, temperature=1.5,
                     top_k=None, seed=seed)
        assert not any(i in (BOS, EOS) for i in r["new_ids"])


def test_prompt_longer_than_context_is_truncated(model, tok):
    """A prompt longer than ctx must not raise; the window slides."""
    long_prompt = "the cat sat on the mat " * 20
    r = generate(model, tok, long_prompt, max_new_tokens=3, temperature=0.0)
    assert len(r["new_ids"]) <= 3


def test_invalid_arguments_rejected(model, tok):
    with pytest.raises(ValueError, match="temperature"):
        generate(model, tok, "x", temperature=-1.0)
    with pytest.raises(ValueError, match="max_new_tokens"):
        generate(model, tok, "x", max_new_tokens=0)
    with pytest.raises(ValueError, match="top_k"):
        generate(model, tok, "x", top_k=0)


def test_eos_stops_generation(monkeypatch, model, tok):
    """If the model emits EOS, generation stops and says so.

    Forcing the argmax to EOS is the only reliable way to test this, since an
    untrained model will not choose it spontaneously.
    """
    real_forward = model.forward

    def forced(tokens, targets=None):
        logits, cache = real_forward(tokens, targets)
        row = logits[-1]
        for i in range(len(row)):
            row[i] = -1e9
        row[EOS] = 1e9
        return logits, cache

    monkeypatch.setattr(model, "forward", forced)
    r = generate(model, tok, "the", max_new_tokens=10, temperature=0.0)
    assert r["stopped_on_eos"] is True
    assert r["new_ids"] == []


def test_diagnostics_are_reported(model, tok):
    r = generate(model, tok, "the", max_new_tokens=20, temperature=1.0, seed=1)
    d = r["diagnostics"]
    assert d["tokens"] == len(r["new_ids"])
    assert 0.0 < d["distinct_ratio"] <= 1.0
    assert d["longest_repeat"] >= 0
    assert d["replacement_chars"] >= 0
    assert 0.0 <= d["whitespace_ratio"] <= 1.0


def test_diagnose_detects_repetition():
    ids = [5] * 30
    d = diagnose(ids, "aaaa")
    assert d["distinct_ratio"] == pytest.approx(1 / 30)
    assert d["longest_repeat"] >= 10


def test_diagnose_handles_empty():
    d = diagnose([], "")
    assert d["tokens"] == 0
    assert d["distinct_ratio"] == 0.0


def test_diagnose_counts_replacement_chars():
    d = diagnose([1, 2], "a\ufffdb\ufffd")
    assert d["replacement_chars"] == 2


def test_perplexity_is_exp_of_loss():
    import math
    assert perplexity(0.0) == pytest.approx(1.0)
    assert perplexity(1.0) == pytest.approx(math.e)
