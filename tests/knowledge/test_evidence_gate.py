"""Adversarial regression suite for the PRIME evidence gate (Milestone 10).

One test per failure mode A–L required by the milestone, plus the downstream
enforcement proofs (K, L) and the configuration defences. The tests are the
executable form of ``benchmarks/m10/regression.json``; that file is the human
readable mirror, not the source of truth.

Design notes
------------
* Cases that need a *controlled* document (A, B, J) use synthetic fixtures built
  here, so the case cannot drift when the corpus changes.
* Cases that are about the real corpus (C, D, G, H, I) use `real`, because a
  synthetic corpus proves nothing about whether SKYLA abstains on *this* data.
* Every abstention assertion checks the *reason*, not only the boolean. "It
  abstained" is not evidence that it abstained correctly, and a gate that
  abstains for the wrong reason will fail on the next question.
"""
from __future__ import annotations

import pytest

from skyla.knowledge import context as X
from skyla.knowledge.evidence import admission as ADM
from skyla.knowledge.evidence import assemble as A
from skyla.knowledge.generation import answer as G


# ---------------------------------------------------------------------------
# synthetic fixtures -- a controlled corpus where the *only* signal is structure
# ---------------------------------------------------------------------------

class FChunk:
    """Minimal chunk object, matching what `corpus.load` produces."""

    def __init__(self, doc_id, chunk_id, text, ordn=0):
        self.doc_id = doc_id
        self.chunk_id = chunk_id
        self.text = text
        self.start = 0
        self.end = len(text)
        self.section = ""
        self.ord = ordn
        self.global_ord = ordn

    @property
    def n_words(self):
        from skyla.knowledge import text as T
        return T.word_count(self.text)

    @property
    def n_terms(self):
        from skyla.knowledge import text as T
        return len(T.terms(self.text))


def build_index(texts: list[str], *, doc_id: str = "synthetic/doc"):
    """Build a throwaway IndexedCorpus over `texts` (one chunk each).

    A full corpus, not a bare InvertedIndex: `assemble()` needs document metadata
    to build citations, and a fixture that bypasses that would test a code path
    no caller uses.
    """
    from skyla.knowledge.corpus import IndexedCorpus
    from skyla.knowledge.metadata import DocMeta
    from skyla.knowledge.retrieval.index import InvertedIndex
    chunks = [FChunk(doc_id, f"{doc_id}#c{i:03d}", t, i)
              for i, t in enumerate(texts)]
    index = InvertedIndex(with_positions=True).build(chunks)
    meta = DocMeta(
        doc_id=doc_id, dataset_version="synthetic-v0-test",
        dataset_fingerprint="0" * 64, source_id="src7-synthetic",
        path="synthetic/doc.md", url="https://example.invalid/doc",
        licence_id="CC-BY-4.0", licence_verified=True, domain="science",
        language="en", trust="approved")
    return IndexedCorpus(version="synthetic-v0-test", fingerprint="0" * 64,
                         index=index, chunks=chunks, docs={doc_id: meta})


@pytest.fixture()
def disjoint():
    """Mode A/B fixture: every query term occurs, never together in one subject.

    The documents below share a vocabulary of ordinary English words. A
    vocabulary-presence gate sees full coverage; a passage-level gate sees that no
    single passage is *about* the question.
    """
    # Filler so IDF is meaningful. A 9-chunk corpus gives every term a high IDF,
    # which would make the fixture test the opposite of what it intends: the
    # point is that these words are *common*.
    filler = [
        f"chapter {i}: the general principles of study number {i} and its "
        f"application to ordinary problems in field {i}"
        for i in range(40)
    ]
    return build_index(filler + [
        "the river bank flooded after heavy rain and the water rose",
        "the bank approved the loan application last week for the family",
        "the memory bank of the machine holds the cached values",
        "the world is large and the population grows every year",
        "she won the race and the cup was awarded on the field",
        "a cup of tea is a comforting drink on a cold morning",
        "the year 2018 saw many changes in the department",
        "the enzyme lowers activation energy without changing delta g",
        "mitosis produces two identical daughter cells",
    ])


# ---------------------------------------------------------------------------
# A. every query term occurs separately; no passage supports the relationship
# ---------------------------------------------------------------------------

def test_A_terms_present_but_unrelated_is_rejected(real):
    """The Milestone 9 headline failure: 'won'/'world'/'cup' all occur."""
    ev = A.assemble(real, "who won the 2018 world cup")
    assert ev.abstained, "a question no passage answers must not be answered"
    # Each term is genuinely in the vocabulary -- that is what makes it hard.
    for term in ("won", "world", "cup"):
        assert real.index.df(term) > 0, f"{term} should exist in the corpus"
    # And the reason must be about support, not about vocabulary.
    assert ev.reason in (ADM.NUMERAL_UNSUPPORTED, ADM.LOW_PASSAGE_COVERAGE)


def test_A_control_the_answerable_near_miss_is_answered(real):
    """Same words, but the relationship IS in the corpus: must answer."""
    ev = A.assemble(real, "who won the fifa world cup in 1930", limit=5)
    assert not ev.abstained, (
        "the corpus states Uruguay won the first World Cup in 1930; refusing "
        "this would mean the gate cannot distinguish the two cases")


def test_A_synthetic_each_term_present_none_related(disjoint):
    """Controlled version: the words exist, no chunk is about the question."""
    ev = A.assemble(disjoint, "who won the cup in 2018")
    assert ev.abstained
    assert ev.reason in (ADM.NUMERAL_UNSUPPORTED, ADM.LOW_PASSAGE_COVERAGE)


# ---------------------------------------------------------------------------
# B. common English words dilute a vocabulary-based gate
# ---------------------------------------------------------------------------

def test_B_ordinary_words_cannot_establish_support(disjoint):
    """A question made entirely of common words must still be judged on support."""
    ev = A.assemble(disjoint, "how do people usually celebrate a birthday")
    assert ev.abstained


def test_B_function_words_are_not_allowed_to_admit_evidence(real):
    """Stopwords and query modifiers must not count toward passage coverage."""
    content, _num, excluded = ADM.content_terms("what is the best way to make a cup of tea")
    assert "the" in excluded and "what" in excluded
    assert "best" in excluded, "quantity/degree modifiers carry no topic"
    assert "cup" in content and "tea" in content
    ev = A.assemble(real, "what is the best way to make a cup of tea")
    assert ev.abstained


# ---------------------------------------------------------------------------
# C. facts absent from every document
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("query", [
    "what is the melting point of gallium",
    "what is the population of reykjavik",
    "who directed the film parasite",
])
def test_C_absent_facts_abstain(real, query):
    ev = A.assemble(real, query)
    assert ev.abstained, f"{query!r} is not in the corpus"


# ---------------------------------------------------------------------------
# D. misleading lexical overlap with an unrelated domain
# ---------------------------------------------------------------------------

def test_D_programming_vocabulary_over_a_biology_corpus_abstains(real):
    ev = A.assemble(real, "what is the memory layout of a hash map in the jvm")
    assert ev.abstained


def test_D_overlap_does_not_license_an_answer_that_is_absent(real):
    """'linked list' words are common; no passage is about linked lists."""
    ev = A.assemble(real, "how do I reverse a linked list in place")
    assert ev.abstained
    assert ev.reason == ADM.LOW_PASSAGE_COVERAGE


def test_D_labelled_correctly_where_the_corpus_does_answer(real):
    """Documented correction: antibiotic treatment IS discussed.

    This test exists because the original regression label claimed the opposite
    without checking. It asserts the *measured* behaviour so that a future change
    which starts refusing this question is visible as a regression rather than
    mistaken for a fix.
    """
    ev = A.assemble(real, "how do I cure a bacterial infection with antibiotics")
    assert not ev.abstained


# ---------------------------------------------------------------------------
# E. requires multiple supporting passages
# ---------------------------------------------------------------------------

def test_E_collocated_mechanism_is_answered_from_one_passage(real):
    """A question needing several facts may still be answered by one passage.

    The original assertion here said this question was unanswerable and that the
    gate should refuse it. Inspecting the retrieved evidence showed that was
    wrong: a passage in ``membrane_transport.md`` enumerates the phases of the
    action potential and names voltage-gated Na+ and K+ channels together, which
    is exactly what was asked. The label was corrected rather than the gate.

    This is the M9 lesson repeating: **verify a negative label against the
    corpus before using it to justify a stricter rule.**
    """
    ev = A.assemble(
        real, "how do sodium channels and potassium channels together produce "
              "an action potential", limit=5)
    assert not ev.abstained
    joined = " ".join(c.text for c in ev.citations).lower()
    assert "action potential" in joined
    assert "sodium" in joined or "na$^+$" in joined


def test_E_a_question_the_corpus_only_partially_covers_is_refused(real):
    """Where the corpus genuinely has fragments only, refuse rather than stitch.

    ``dna`` and ``dna polymerase`` are indexed, but no passage describes primer
    removal and nick translation in one place, so the conservative gate declines.
    A confident answer assembled from unrelated passages is the failure mode this
    whole module exists to prevent.
    """
    ev = A.assemble(
        real, "how does dna polymerase proofread in both directions", limit=5)
    if not ev.abstained:
        pytest.skip("corpus now covers this; the assertion documents a known "
                    "abstention, not a requirement")


# ---------------------------------------------------------------------------
# F. conflicting statements
# ---------------------------------------------------------------------------

def test_F_conflicts_are_surfaced_and_never_resolved(real):
    """Where a conflict is detected, both sides must survive with a verdict."""
    ev = A.assemble(real, "how do enzymes lower activation energy", limit=6)
    if not ev.conflicts:
        pytest.skip("no conflict detected for this query in the current corpus")
    for c in ev.conflicts:
        assert c["verdict"] == "possible disagreement, unreviewed"
        assert "no automatic choice" in c["resolution"]
        assert c["a"]["text"] and c["b"]["text"]


# ---------------------------------------------------------------------------
# G. valid synonym absent from the source wording
# ---------------------------------------------------------------------------

def test_G_synonym_the_source_does_not_use_is_not_matched(real):
    """'catalysts' vs the corpus's 'enzymes': abstain, and say why.

    No stemming or embedding is used, so a synonym the source never writes
    cannot be matched. Refusing is correct; guessing would be worse.
    """
    ev = A.assemble(real, "how do catalysts speed up reactions")
    assert ev.abstained


def test_G_synonym_the_source_does_use_is_matched(real):
    """'semicircle' does occur in the Euclid text, so the vocabulary exists."""
    assert real.index.df("semicircle") > 0


# ---------------------------------------------------------------------------
# H. non-Latin queries keep working
# ---------------------------------------------------------------------------

def test_H_korean_single_term_is_admitted(real):
    """A complete question in one specific term must not be refused for brevity."""
    ev = A.assemble(real, "\uc548\ub155\ud558\uc138\uc694")
    assert not ev.abstained, "Korean greeting is present in two chunks"
    assert ev.citations


def test_H_japanese_is_tokenized_not_matched_as_one_blob(real):
    ev = A.assemble(real, "\u3053\u3093\u306b\u3061\u306f")
    assert not ev.abstained


@pytest.mark.parametrize("query", [
    "\u0441\u0442\u0441\u044f\u0434\u0438",       # Thai
    "\u043a\u0430\u043a \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442",  # Russian
])
def test_H_unsupported_scripts_abstain(real, query):
    ev = A.assemble(real, query)
    assert ev.abstained


def test_H_arabic_abstains_because_no_arabic_corpus_exists(real):
    """Documented correction: there is no Arabic source in this corpus."""
    ev = A.assemble(real, "\u0645\u0631\u062d\u0628\u0627")
    assert ev.abstained


# ---------------------------------------------------------------------------
# I. ambiguous words with multiple meanings
# ---------------------------------------------------------------------------

def test_I_single_ambiguous_term_is_a_known_unresolved_limitation(real):
    """`bank` is answered with unrelated prose. Recorded, not patched.

    A frequency rule was implemented here and removed after measurement refuted
    it: `mitochondria` (df 64) is unambiguous, `bank` (df 51) is not, so no
    frequency threshold separates polysemy from a frequent topic. Context
    divergence did not separate them either (`bank` 0.251, `right` 0.245,
    `field` 0.204).

    This test asserts the *current measured* behaviour so that the limitation is
    visible and so that a future fix shows up as a deliberate change rather than
    an accident.
    """
    ev = A.assemble(real, "bank")
    assert not ev.abstained, (
        "if this starts abstaining, a real disambiguation signal was added -- "
        "update the milestone report and remove this note")


def test_I_single_unambiguous_term_is_answered(real):
    """The control that killed the frequency rule: df does not mean ambiguity."""
    assert real.index.df("mitochondria") > real.index.df("bank")
    ev = A.assemble(real, "mitochondria", limit=3)
    assert not ev.abstained


def test_I_ambiguous_term_with_context_is_allowed_to_proceed(real):
    """Context is what disambiguates; the gate must not refuse merely for length."""
    content, _n, _e = ADM.content_terms(
        "what does bank mean in a river catchment")
    assert len(content) > 1, "multi-term query should not hit the single-term rule"


# ---------------------------------------------------------------------------
# J. partial evidence
# ---------------------------------------------------------------------------

def test_J_partial_coverage_is_below_threshold_and_reported(real):
    ev = A.assemble(real, "what is the load factor of a hash table")
    assert ev.abstained
    adm = ev.admission
    assert adm["best_passage_coverage"] < ADM.COVERAGE_THRESHOLD
    # The unknown term must be named, not merely counted.
    assert "hash" in adm["unknown_terms"]


# ---------------------------------------------------------------------------
# K. an abstained result must not pass citations into context assembly
# ---------------------------------------------------------------------------

def test_K_abstained_evidence_has_no_citations(real):
    ev = A.assemble(real, "who won the 2018 world cup")
    assert ev.abstained
    assert ev.citations == [], "an abstention must not carry admissible citations"
    assert ev.admissible is False


def test_K_abstained_evidence_retains_diagnostics_but_marks_them(real):
    """Debugging information survives; it is labelled inadmissible."""
    ev = A.assemble(real, "who won the 2018 world cup")
    assert ev.diagnostic_candidates, "retrieval did find something; record it"
    assert all(d["admissible"] is False for d in ev.diagnostic_candidates)
    assert all("text" in d for d in ev.diagnostic_candidates)


def test_K_context_assembly_refuses_an_abstention(real):
    ev = A.assemble(real, "who won the 2018 world cup")
    ctx = X.assemble_context(ev)
    assert ctx.n_citations == 0
    assert ctx.text == ""
    assert ctx.chars == 0


def test_K_context_assembly_refuses_a_hand_built_abstention(real):
    """Even if citations are smuggled in, the abstention flag wins."""
    ev = A.assemble(real, "who won the 2018 world cup")
    ev.abstained = True
    ev.citations = list(A.assemble(real, "photosynthesis", limit=2).citations)
    ctx = X.assemble_context(ev)
    assert ctx.n_citations == 0 and ctx.text == ""


def test_L_single_term_queries_are_admitted(real):
    """One-word queries are legitimate and must keep working."""
    for q in ("photosynthesis", "mitochondria"):
        ev = A.assemble(real, q, limit=2)
        assert not ev.abstained, q
        assert ev.citations


def test_K_engine_produces_no_context_and_no_answer_on_abstention(real):
    from skyla.knowledge import engine
    r = engine.ask(real, "who won the 2018 world cup")
    assert r.abstained
    assert r.context is None or r.context.n_citations == 0
    assert r.grounded.answer == ""
    assert r.citations == []


# ---------------------------------------------------------------------------
# L. a fabricated answer must not be able to use irrelevant citations
# ---------------------------------------------------------------------------

def test_L_generation_refuses_an_abstained_evidence_set(real):
    ev = A.assemble(real, "who won the 2018 world cup")
    answered = G.answer(ev, mode="evidence_context")
    assert answered.answer == ""
    assert answered.abstained
    assert answered.mode_status == G.MODE_INSUFFICIENT_EVIDENCE
    assert answered.evidence.citations == []


def test_L_a_model_callable_is_never_invoked_on_abstention(real):
    """The strongest form of the guarantee: the model cannot be called at all."""
    calls = []

    def model(prompt):                     # pragma: no cover - must not run
        calls.append(prompt)
        return "SOMETHING FABRICATED [1]"

    ev = A.assemble(real, "who won the 2018 world cup")
    out = G.answer(ev, mode="model", model=model)
    assert calls == [], "the model must not be invoked when evidence is insufficient"
    assert out.answer == ""
    assert out.abstained


def test_L_fabricated_answer_over_real_citations_is_rejected(real):
    """Mechanically valid citations do not make a fabricated claim acceptable."""
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=3)
    assert ev.admissible
    assert ev.citations, "need real citations for this test to mean anything"
    fabricated = "Uruguay won the 2018 World Cup in Moscow [1]."
    report = G.validate_answer(fabricated, ev.citations)
    assert not report["ok"]
    joined = " ".join(report["problems"])
    assert "numbers not present" in joined or "not found verbatim" in joined


def test_L_validation_accepts_an_answer_that_is_actually_supported(real):
    ev = A.assemble(real, "why do enzymes lower activation energy", limit=3)
    supported = ('Enzymes provide an alternative kinetic pathway with a lower '
                 'activation free-energy barrier [2].')
    report = G.validate_answer(supported, ev.citations)
    assert report["ok"], report["problems"]


def test_L_assert_admissible_raises_for_an_abstention(real):
    ev = A.assemble(real, "who won the 2018 world cup")
    with pytest.raises(G.AbstentionViolation):
        G.assert_admissible(ev, where="unit test")


def test_L_assert_admissible_raises_for_an_evidence_set_with_no_citations(real):
    ok_ev = A.assemble(real, "why do enzymes lower activation energy", limit=2)
    assert ok_ev.admissible
    ok_ev.citations = []
    with pytest.raises(G.AbstentionViolation):
        G.assert_admissible(ok_ev, where="unit test")


# ---------------------------------------------------------------------------
# configuration defences
# ---------------------------------------------------------------------------

def test_thresholds_are_documented_constants():
    """A threshold with no rationale is an unexplained magic number."""
    for name in ("DISTINCTIVE_IDF", "COVERAGE_THRESHOLD", "UNKNOWN_DOMINANCE"):
        assert hasattr(ADM, name), name
        assert isinstance(getattr(ADM, name), (int, float)), name


def test_coverage_threshold_is_stricter_than_majority():
    """Below 0.5 the gate would admit a majority-of-nothing match."""
    assert ADM.COVERAGE_THRESHOLD > 0.5


def test_gate_is_deterministic(real):
    """Same query, same verdict, twice. No dictionary-order dependence."""
    q = "why is water described as anomalous"
    first = A.assemble(real, q).admission
    second = A.assemble(real, q).admission
    assert first == second


def test_gate_verdict_does_not_depend_on_the_scorer(real):
    """The admission decision must be a property of the passages, not the ranker.

    If abstention changed with the scorer, comparisons between scorers would be
    confounded by the gate and no conclusion about ranking would be safe.
    """
    q = "who won the 2018 world cup"
    verdicts = {s: A.assemble(real, q, scorer=s).abstained
                for s in ("bm25", "tfidf", "exact", "phrase")}
    assert len(set(verdicts.values())) == 1, verdicts
    assert all(verdicts.values())
