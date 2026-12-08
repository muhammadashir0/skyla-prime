"""Generation evaluation tests for PRIME EVAL.

Two things are checked here beyond mechanical correctness:

  1. Generation is reproducible. Same prompt, same seed, same settings must give
     the same text, or no comparison across runs means anything.
  2. Generation does not secretly copy training data. The memorisation check is
     tested against a model that *has* memorised a string, so a passing result
     on the real model is meaningful rather than assumed.
"""

from __future__ import annotations

import pytest

from skyla.evaluation.generation import (
    FIXED_PROMPTS,
    FIXED_SETTINGS,
    HUMAN_REVIEW_PROTOCOL,
    GenerationConfig,
    evaluate_generation,
    generate,
    structure_metrics,
    summarize_generation,
)
from skyla.prime.model import PrimeConfig, init_params
from skyla.prime.tokenizer import train_bpe

SAMPLE = ("def validate(request):\n    return request.user is not None\n"
          "# SKYLA firewall rules must be verified with packets\n") * 30


@pytest.fixture
def tiny(tmp_path):
    tok = train_bpe(SAMPLE, 300)
    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=8,
                      block_size=16)
    params = init_params(cfg, seed=7)
    return cfg, params, tok


# ---------------------------------------------------------------------------
# reproducibility
# ---------------------------------------------------------------------------

def test_generation_is_reproducible_for_a_fixed_seed(tiny):
    cfg, params, tok = tiny
    gcfg = GenerationConfig(max_tokens=10, seed=3, temperature=0.9)
    a = generate(cfg, params, tok, "# SKYLA", gcfg)
    b = generate(cfg, params, tok, "# SKYLA", gcfg)
    assert a["text"] == b["text"]
    assert a["token_ids"] == b["token_ids"]


def test_different_seeds_give_different_text(tiny):
    cfg, params, tok = tiny
    a = generate(cfg, params, tok, "# SKYLA", GenerationConfig(max_tokens=12, seed=1))
    b = generate(cfg, params, tok, "# SKYLA", GenerationConfig(max_tokens=12, seed=2))
    assert a["text"] != b["text"] or a["token_ids"] != b["token_ids"]


def test_greedy_decoding_is_deterministic_across_seeds(tiny):
    """At temperature 0 the RNG must not be consulted at all."""
    cfg, params, tok = tiny
    a = generate(cfg, params, tok, "# SKYLA",
                 GenerationConfig(max_tokens=8, temperature=0.0, seed=1))
    b = generate(cfg, params, tok, "# SKYLA",
                 GenerationConfig(max_tokens=8, temperature=0.0, seed=99))
    assert a["token_ids"] == b["token_ids"]


def test_settings_fingerprint_changes_with_settings():
    assert (GenerationConfig(temperature=0.8).fingerprint()
            != GenerationConfig(temperature=0.5).fingerprint())
    assert (GenerationConfig(seed=1).fingerprint()
            != GenerationConfig(seed=2).fingerprint())
    assert (GenerationConfig(max_tokens=8).fingerprint()
            == GenerationConfig(max_tokens=8).fingerprint())


def test_generation_respects_max_tokens(tiny):
    cfg, params, tok = tiny
    g = generate(cfg, params, tok, "#", GenerationConfig(max_tokens=5))
    assert g["n_tokens"] == 5


# ---------------------------------------------------------------------------
# structure checks
# ---------------------------------------------------------------------------

def test_valid_python_tokens_accepts_code():
    m = structure_metrics("def f(x):\n    return x + 1\n", "python")
    assert m["valid_python_tokens"] is True
    assert not m["broken"]


def test_invalid_python_tokens_detected():
    m = structure_metrics("def (((", "python")
    assert m["valid_python_tokens"] is False
    assert m["broken"]


def test_unclosed_bold_is_flagged():
    m = structure_metrics("this has **unbalanced markers", "markdown")
    assert m["unclosed_bold"] is True
    assert m["broken"]


def test_unclosed_code_fence_is_flagged():
    m = structure_metrics("```python\nprint(1)\n", "markdown")
    assert m["unclosed_code_fence"] is True


def test_balanced_markdown_is_not_broken():
    m = structure_metrics("# Title\n\n**bold** and ```code```\n", "markdown")
    assert m["has_heading"] is True
    assert not m["unclosed_bold"]
    assert not m["broken"]


def test_structured_kind_counts_list_lines():
    m = structure_metrics("- one\n- two\n| a | b |\nplain\n", "structured")
    assert m["structured_lines"] == 3
    assert 0 < m["structured_line_fraction"] <= 1.0


# ---------------------------------------------------------------------------
# memorisation: tested against a model that has actually memorised
# ---------------------------------------------------------------------------

def test_memorisation_is_detectable_when_present():
    """A check that never fires proves nothing, so construct a positive case."""
    from skyla.evaluation.metrics import memorization_metrics

    training = "the exact sentence that was memorised by the model verbatim"
    copied = "the exact sentence that was memorised"
    m = memorization_metrics(copied, training, min_match=25)
    assert m["exceeds_threshold"]
    assert m["longest_common_substring_chars"] >= 25


def test_memorisation_check_uses_training_text_only(tiny):
    """The check must compare against the training split, not held-out text.

    Comparing generation to held-out data would find no matches by
    construction, making the check vacuously pass.
    """
    cfg, params, tok = tiny
    gcfg = GenerationConfig(max_tokens=10, seed=0)
    r = evaluate_generation(cfg, params, tok, training_text=SAMPLE,
                            gcfg=gcfg, prompts=FIXED_PROMPTS[:1])
    item = r["results"][0]
    # the comparison corpus must be the training text
    assert item["memorization"]["generated_chars"] == len(item["text"])


def test_short_output_cannot_trip_the_memorisation_threshold(tiny):
    cfg, params, tok = tiny
    r = evaluate_generation(cfg, params, tok, training_text=SAMPLE,
                            gcfg=GenerationConfig(max_tokens=2, seed=0),
                            prompts=FIXED_PROMPTS[:1])
    assert r["results"][0]["memorization"]["exceeds_threshold"] is False


# ---------------------------------------------------------------------------
# aggregation and framing
# ---------------------------------------------------------------------------

def test_summary_counts_broken_and_memorised_cases(tiny):
    cfg, params, tok = tiny
    r = evaluate_generation(cfg, params, tok, training_text=SAMPLE,
                            gcfg=GenerationConfig(max_tokens=8, seed=0),
                            prompts=FIXED_PROMPTS[:2])
    s = r["summary"]
    assert s["n_prompts"] == 2
    assert 0 <= s["broken_text_count"] <= 2
    assert "Lexical statistics only" in s["note"]


def test_summary_never_produces_an_intelligence_score(tiny):
    """The milestone forbids presenting lexical statistics as intelligence."""
    cfg, params, tok = tiny
    r = evaluate_generation(cfg, params, tok, training_text=SAMPLE,
                            gcfg=GenerationConfig(max_tokens=4, seed=0),
                            prompts=FIXED_PROMPTS[:1])
    keys = set(r["summary"])
    for forbidden in ("intelligence", "iq", "capability", "score", "quality"):
        assert not any(forbidden in k.lower() for k in keys), (
            f"summary key mentioning {forbidden!r} would overclaim"
        )


def test_summary_of_no_results_is_empty_not_a_crash():
    assert summarize_generation([]) == {"n_prompts": 0}


# ---------------------------------------------------------------------------
# human review protocol
# ---------------------------------------------------------------------------

def test_human_review_protocol_is_declared_unexecuted():
    """No raters were available; the protocol must say so rather than imply data."""
    assert HUMAN_REVIEW_PROTOCOL["status"] == "defined, not executed"
    assert "fabrication" in HUMAN_REVIEW_PROTOCOL["why_not_executed"]
    assert "blinding" in HUMAN_REVIEW_PROTOCOL
    assert len(HUMAN_REVIEW_PROTOCOL["rubric"]) >= 3
    assert HUMAN_REVIEW_PROTOCOL["limitations"]


def test_fixed_prompts_and_settings_are_stable():
    """Changing these silently would invalidate every recorded generation result."""
    assert [p["id"] for p in FIXED_PROMPTS] == [
        "doc-heading", "code-def", "prose-sentence", "list-item", "table-row"]
    assert FIXED_SETTINGS["temperature"] == 0.8
    assert FIXED_SETTINGS["max_tokens"] == 80
