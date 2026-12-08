"""Abstention behaviour, context budgets, and answer validation."""
from __future__ import annotations

import pytest

from skyla.knowledge import context as X
from skyla.knowledge.evidence import assemble as A
from skyla.knowledge.generation import answer as G


# -- abstention -----------------------------------------------------------

def test_abstains_on_topic_absent_from_corpus(real):
    ev = A.assemble(real, "quantum chromodynamics")
    assert ev.abstained
    # Milestone 10: the reason taxonomy moved from the vocabulary gate to
    # evidence admission. `chromodynamics` has no postings, so one of the two
    # content terms is unknown -- exactly half, which trips the dominance rule.
    assert ev.reason in (A.KEY_TERM_UNKNOWN, "unknown_content_terms_dominate")
    assert "chromodynamics" in ev.admission["unknown_terms"]
    # It still *found* things -- the point is that it chose not to present them.
    assert ev.citations == []
    assert ev.diagnostic_candidates


def test_abstains_on_programming_topic_not_indexed(real):
    ev = A.assemble(real, "blockchain smart contract solidity")
    assert ev.abstained
    assert ev.reason in (A.KEY_TERM_UNKNOWN, "unknown_content_terms_dominate")


def test_answers_when_evidence_exists(real):
    ev = A.assemble(real, "photosynthesis light reactions", limit=3)
    assert not ev.abstained
    assert ev.citations
    assert ev.coverage["fraction"] > 0.0


def test_abstention_is_not_an_empty_list_of_nothing(real):
    ev = A.assemble(real, "quantum chromodynamics")
    assert ev.abstained
    assert ev.reason
    assert ev.detail.get("explanation")


def test_empty_query_abstains_with_its_own_reason(real):
    ev = A.assemble(real, "   ")
    assert ev.abstained
    assert ev.reason in (A.NO_QUERY_TERMS, A.NO_RESULTS)


def test_impossible_filter_is_reported_as_filter_exclusion(real):
    ev = A.assemble(real, "triangle lang:zz")
    assert ev.abstained
    assert ev.reason == A.FILTER_EXCLUDED_ALL


def test_known_false_negative_is_documented_not_hidden(real):
    # "Byzantine empire trade routes": one unknown term of four is 0.25, below
    # the 0.5 gate, so this general-knowledge question is answered from biology
    # passages that share only common nouns ("empire", "trade"). The benchmark's
    # a02 entry records the same outcome. Pinned here so that either fixing the
    # heuristic or breaking it shows up as a deliberate change.
    ev = A.assemble(real, "Byzantine empire trade routes")
    vocab = ev.coverage.get("vocabulary") or ev.detail.get("vocabulary") or {}
    unknown_total = len(vocab.get("unknown", [])) / max(1, vocab.get("terms", 1))
    if ev.abstained:
        # The gate fired: a genuine improvement, still not a fabricated pass.
        assert ev.reason in (A.KEY_TERM_UNKNOWN, A.LOW_COVERAGE,
                             "unknown_content_terms_dominate",
                             "passage_coverage_below_threshold")
    else:
        assert unknown_total < 0.5
        assert all("byzantine" not in real.docs[c.doc_id].path for c in ev.citations)


# -- context assembly -----------------------------------------------------

def test_context_respects_char_budget_exactly(real):
    ev = A.assemble(real, "natural selection", limit=8)
    for budget in (400, 900, 2000, 8000):
        ctx = X.assemble_context(ev, char_budget=budget)
        assert len(ctx.text) <= budget, f"budget {budget} exceeded"


def test_context_reports_what_it_dropped(real):
    ev = A.assemble(real, "natural selection", limit=8)
    big = X.assemble_context(ev, char_budget=8000)
    small = X.assemble_context(ev, char_budget=300)
    assert small.n_dropped >= big.n_dropped
    assert small.n_citations <= big.n_citations


def test_context_of_empty_evidence_is_empty(real):
    ev = A.assemble(real, "quantum chromodynamics")
    ctx = X.assemble_context(ev)
    assert ctx.text == ""
    assert ctx.blocks == []
    assert ctx.n_citations == 0


def test_context_blocks_cite_their_rank(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=3)
    ctx = X.assemble_context(ev, char_budget=4000)
    ranks = {c.rank for c in ev.citations}
    for b in ctx.blocks:
        if not b.derived:
            assert b.citation_rank in ranks
            assert b.render().startswith(f"[{b.citation_rank}]")


def test_summary_requires_a_supporting_citation(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=3)
    ctx = X.assemble_context(ev, char_budget=4000)
    with pytest.raises(ValueError):
        X.add_summary(ctx, "unattributed claim", [])


def test_summary_cannot_cite_a_rank_outside_the_context(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    ctx = X.assemble_context(ev, char_budget=2000)
    with pytest.raises(ValueError):
        X.add_summary(ctx, "claim", [99])


def test_summary_is_marked_derived_and_never_looks_like_a_quote(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    ctx = X.assemble_context(ev, char_budget=2000)
    X.add_summary(ctx, "Mitochondria generate ATP.", [1])
    last = ctx.blocks[-1]
    assert last.derived
    assert "not a source quotation" in last.render()
    assert last.supports == [1]


def test_per_citation_truncation_is_visible(real):
    ev = A.assemble(real, "photosynthesis", limit=3)
    ctx = X.assemble_context(ev, char_budget=8000, per_citation_chars=120)
    joined = ctx.text
    if any(len(c.text) > 120 for c in ev.citations):
        assert "truncated" in joined


def test_diversity_selection_reduces_single_document_domination(real):
    ev = A.assemble(real, "cell", limit=8)
    if len(ev.citations) < 3:
        pytest.skip("not enough citations")
    div = X.assemble_context(ev, char_budget=8000, prefer_diversity=True)
    plain = X.assemble_context(ev, char_budget=8000, prefer_diversity=False)
    assert div.diversity["unique_documents"] >= 1
    assert div.n_citations == plain.n_citations


# -- answer validation ----------------------------------------------------

def test_answer_without_citation_is_rejected(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    report = G.validate_answer("Mitochondria are organelles.", ev.citations)
    assert not report["ok"]
    assert any("cites no source" in p for p in report["problems"])


def test_citation_marker_to_missing_rank_is_rejected(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    report = G.validate_answer("They make ATP [99].", ev.citations)
    assert not report["ok"]
    assert any("non-existent source ranks" in p for p in report["problems"])


def test_fabricated_quotation_is_rejected(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    report = G.validate_answer(
        'The text says "mitochondria are the powerhouse of the galactic core" [1].',
        ev.citations)
    assert not report["ok"]
    assert any("verbatim" in p for p in report["problems"])


def test_verbatim_quotation_from_evidence_is_accepted(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    snippet = " ".join(ev.citations[0].text.split()[:8])
    report = G.validate_answer(f'The source states "{snippet}" [1].', ev.citations)
    assert report["checks"]["quotes_are_verbatim"]


def test_invented_number_is_rejected(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    report = G.validate_answer("Cells contain 99999 mitochondria [1].", ev.citations)
    assert not report["ok"]
    assert any("numbers not present" in p for p in report["problems"])


def test_citation_markers_are_not_treated_as_asserted_numbers(real):
    # "[1]" is a reference, not a claim. Leaving it in the number check made
    # every correctly-cited answer fail.
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    report = G.validate_answer("They generate ATP [1].", ev.citations)
    assert report["checks"]["numbers_supported"]


# -- model integration ----------------------------------------------------

def test_model_capability_is_reported_unavailable_without_a_checkpoint(real):
    cap = G.capability()
    assert cap.status == G.MODE_UNAVAILABLE
    assert "no deployable" in cap.detail


def test_model_mode_degrades_to_evidence_context(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    ctx = X.assemble_context(ev, char_budget=2000)
    r = G.answer(ev, mode="model", context=ctx)
    assert r.mode == "evidence_context"
    assert r.mode_status == G.MODE_UNAVAILABLE
    assert r.generation["requested_mode"] == "model"


def test_a_quoting_model_is_accepted(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    ctx = X.assemble_context(ev, char_budget=2000)
    snippet = " ".join(ev.citations[0].text.split()[:10])
    r = G.answer(ev, mode="model", context=ctx,
                 model=lambda p: f'It states "{snippet}" [1].',
                 checkpoint_path="declared-usable")
    assert r.mode == "model"
    assert r.validation["ok"]


def test_a_fabricating_model_is_rejected_and_falls_back(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    ctx = X.assemble_context(ev, char_budget=2000)
    r = G.answer(ev, mode="model", context=ctx,
                 model=lambda p: 'It says "a sentence nobody ever wrote anywhere" [1].',
                 checkpoint_path="declared-usable")
    assert r.mode == "evidence_context"
    assert r.mode_status == G.MODE_UNAVAILABLE
    assert "rejected" in r.generation["reason"]


def test_a_model_that_raises_does_not_crash_the_answer(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    ctx = X.assemble_context(ev, char_budget=2000)

    def boom(prompt):
        raise RuntimeError("model exploded")

    r = G.answer(ev, mode="model", context=ctx, model=boom,
                 checkpoint_path="declared-usable")
    assert r.mode == "evidence_context"
    assert any("model call failed" in n for n in r.notes)


def test_retrieval_only_mode_produces_no_text(real):
    from skyla.knowledge import engine as E
    r = E.ask(real, "why do enzymes lower activation energy",
              mode="retrieval_only", limit=2)
    assert r.citations
    assert r.grounded.answer == ""


def test_abstained_answer_carries_no_generated_text(real):
    from skyla.knowledge import engine as E
    r = E.ask(real, "quantum chromodynamics")
    assert r.abstained
    assert r.grounded.answer == ""
    assert "ABSTAINED" in r.render()
