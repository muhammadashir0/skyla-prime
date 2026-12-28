"""Tests for v0.2 generation evaluation.

These pin two things: that the metrics detect the failures they claim to
detect, and that nothing in the module can be read as a capability claim.
"""

from __future__ import annotations

import pytest

from skyla.evaluation.generation_v2 import (
    FIXED_PROMPTS,
    GenerationSettings,
    analyse_sample,
    distinct_n,
    lexical_coherence,
    longest_repeat_run,
    memorisation,
    prompt_retention,
    repetition_rate,
    structure_score,
    summarize,
    utf8_status,
)

TRAINING = ("def authenticate(username, password):\n"
            "    return check_credentials(username, password)\n") * 40


# ---------------------------------------------------------------------------
# fixed prompts
# ---------------------------------------------------------------------------

def test_prompts_are_fixed_and_documented():
    assert len(FIXED_PROMPTS) >= 5
    ids = [p["id"] for p in FIXED_PROMPTS]
    assert len(ids) == len(set(ids)), "prompt ids must be unique"
    for p in FIXED_PROMPTS:
        assert p["prompt"]
        assert p["domain"]
        assert p["expects"], "each prompt states what a continuation should look like"


def test_settings_are_reproducible():
    a = GenerationSettings(seed=7)
    b = GenerationSettings(seed=7)
    assert a.as_dict() == b.as_dict()
    assert a.fingerprint() == b.fingerprint()
    assert GenerationSettings(seed=8).fingerprint() != a.fingerprint()


# ---------------------------------------------------------------------------
# diversity
# ---------------------------------------------------------------------------

def test_distinct_n_on_a_constant_sequence():
    assert distinct_n([5] * 10, 1) == pytest.approx(0.1)
    assert distinct_n([5] * 10, 2) == pytest.approx(1 / 9)


def test_distinct_n_on_a_novel_sequence():
    toks = list(range(20))
    assert distinct_n(toks, 1) == 1.0
    assert distinct_n(toks, 2) == 1.0


def test_distinct_n_handles_short_input():
    assert distinct_n([1, 2], 5) == 0.0
    assert distinct_n([], 1) == 0.0


def test_repetition_rate_flags_a_loop():
    looping = [1, 2, 3] * 10
    varied = list(range(30))
    assert repetition_rate(looping, 3) > 0.8
    assert repetition_rate(varied, 3) == 0.0


# ---------------------------------------------------------------------------
# repeat runs: the bug this replaced
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("tokens,expected", [
    ([1, 2, 3] * 4, 6),          # period 3
    ([7] * 8, 4),                # period 1
    ([1, 2] * 5, 4),             # period 2
    (list(range(12)), 0),        # no repetition
    ([1, 2, 3, 4, 5, 1, 2, 3, 4, 5], 5),
])
def test_longest_repeat_run(tokens, expected):
    """Regression: this returned 0 for every period-3 cycle.

    The original implementation grew the candidate length and broke on the
    first mismatch, so a period-3 cycle failed the length-1 test and the real
    period was never tried -- the exact failure the metric exists to catch.
    """
    assert longest_repeat_run(tokens) == expected


def test_longest_repeat_run_reports_the_block_size_not_the_run_length():
    """The return value is the repeated *block* size, not total run length.

    [1,1,2,2] repeats single tokens at positions 0 and 2, so the block is 1.
    Documenting this here because it is easy to misread as "4 tokens repeated".
    """
    assert longest_repeat_run([1, 1, 2, 2]) == 1
    assert longest_repeat_run([9] * 6) == 3


# ---------------------------------------------------------------------------
# UTF-8
# ---------------------------------------------------------------------------

def test_utf8_accepts_multibyte_text():
    st = utf8_status("héllo – ✓")
    assert st["valid"] and st["replacement_chars"] == 0
    assert st["n_bytes"] > st["n_chars"]


def test_utf8_reports_replacement_characters():
    st = utf8_status("ok \ufffd broken")
    assert st["valid"] is True
    assert st["replacement_chars"] == 1


def test_utf8_rejects_lone_surrogates():
    """A byte-level model can emit a surrogate; encoding must then fail."""
    st = utf8_status("bad \ud800 here")
    assert st["valid"] is False


# ---------------------------------------------------------------------------
# memorisation
# ---------------------------------------------------------------------------

def test_memorisation_detects_a_verbatim_copy():
    sample = TRAINING[:80]
    m = memorisation(sample, TRAINING)
    assert m["longest_match"] >= 40


def test_memorisation_finds_nothing_in_novel_text():
    m = memorisation("zzz qqq vvv www xxx yyy", TRAINING)
    assert m["longest_match"] == 0


def test_memorisation_handles_empty_inputs():
    assert memorisation("", TRAINING)["longest_match"] == 0
    assert memorisation("text", "")["longest_match"] == 0


def test_memorisation_does_not_publish_short_matches():
    """Short overlaps are coincidence, not recitation, and are not returned."""
    m = memorisation(TRAINING[:60], TRAINING)
    assert m["longest_match"] >= 40
    # matched_text is only populated for long, clearly-recited spans
    if m["longest_match"] < 100:
        assert m["matched_text"] == ""


# ---------------------------------------------------------------------------
# prompt continuation
# ---------------------------------------------------------------------------

def test_prompt_continuation_is_recognised():
    r = prompt_retention("The deployment process requires care.", 
                         "The deployment process requires")
    assert r["continues_prompt"] is True


def test_restarting_instead_of_continuing_is_flagged():
    r = prompt_retention("Something unrelated.", "The deployment process requires")
    assert r["continues_prompt"] is False


def test_empty_continuation_is_not_a_continuation():
    r = prompt_retention("Prompt only", "Prompt only")
    assert r["continues_prompt"] is False


def test_verbatim_prompt_repetition_is_flagged():
    p = "The deployment process requires"
    r = prompt_retention(f"{p} {p}", p)
    assert r["continues_prompt"] is False


# ---------------------------------------------------------------------------
# coherence: explicitly a weak proxy
# ---------------------------------------------------------------------------

def test_coherence_scores_vocabulary_reuse():
    hi = lexical_coherence(
        "The deployment process requires staging the database",
        "The deployment process requires", "prose")
    lo = lexical_coherence(
        "Zebras gallop across distant plains",
        "The deployment process requires", "prose")
    assert hi["score"] > lo["score"]


def test_coherence_labels_itself_as_weak():
    r = lexical_coherence("anything at all here", "a prompt", "prose")
    assert "not understanding" in r["note"]


# ---------------------------------------------------------------------------
# structure
# ---------------------------------------------------------------------------

def test_python_structure_detects_an_indented_body():
    r = structure_score("def f():\n    return 1\n", "python")
    assert r["has_colon_body"] is True
    assert "not parsed" in r["note"]


def test_python_structure_rejects_a_flat_continuation():
    r = structure_score("def f():\nreturn 1\n", "python")
    assert r["has_colon_body"] is False


def test_shell_structure_detects_an_assignment():
    assert structure_score("A=1\n", "shell")["assignment_shaped"] is True


# ---------------------------------------------------------------------------
# aggregate: no capability claims
# ---------------------------------------------------------------------------

def test_summary_carries_an_explicit_claim_boundary():
    s = summarize([_sample("The deployment process requires care.", "prose")])
    assert "do not" in s["claim_boundary"].lower()
    for word in ("reasoning", "capability"):
        assert word in s["claim_boundary"]


def test_summary_flags_degenerate_samples():
    good = _sample("The deployment process requires careful staging.", "prose")
    bad = _sample("a a a a a a a a a a a a a a a a", "prose")
    s = summarize([good, bad])
    assert s["degenerate_samples"] >= 1
    assert s["degenerate_share"] > 0


def test_summary_of_nothing_is_empty_not_an_error():
    assert summarize([]) == {"n": 0}


def test_analyse_sample_has_no_capability_field():
    d = analyse_sample("The deployment process requires care.",
                       "The deployment process requires", "prose",
                       [1, 2, 3, 4, 5], TRAINING)
    forbidden = {"reasoning", "intelligence", "capability", "smart", "quality"}
    assert not (forbidden & set(d))


def _sample(text, domain):
    """Token ids must reflect repetition in the text.

    Passing character positions as token ids (as an earlier version of this
    helper did) makes every sample look perfectly diverse, because 0,1,2,... are
    all distinct. Real repetition lives in the *words*.
    """
    vocab: dict[str, int] = {}
    ids = []
    for word in text.split():
        ids.append(vocab.setdefault(word, len(vocab)))
    return analyse_sample(text, "The deployment process requires", domain,
                          ids, TRAINING)
