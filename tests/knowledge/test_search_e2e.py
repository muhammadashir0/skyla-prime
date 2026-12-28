"""End-to-end retrieval against the real indexed corpus.

These tests assert properties of the *actual* four approved datasets. They are
session-scoped on the `real` fixture (8 s to build once) and are the tests that
would catch a regression that a synthetic corpus cannot: a tokenizer mismatch on
Japanese, a protected document reaching a result, a citation that no longer
matches the stored bytes.
"""
from __future__ import annotations

import pytest

from skyla.knowledge import corpus as C
from skyla.knowledge import search as S
from skyla.knowledge import text as T


def test_corpus_loads_the_four_domain_versions(real):
    assert real.stats["n_documents"] >= 440
    assert real.stats["n_chunks"] > 5000
    assert "mathematics" in real.version and "science" in real.version


def test_three_quarantined_documents_are_excluded(real):
    # M7 identified three documents with REVIEW findings; they must not be
    # servable. The count is asserted so a change in quarantine behaviour fails
    # loudly rather than quietly admitting them.
    assert real.stats["rejected"].get("unreviewed_quarantine") == 3


def test_no_rejected_document_is_in_the_index(real):
    rejected = set()
    for ids in real.stats["rejected_ids"].values():
        rejected.update(ids)
    assert rejected
    assert not (rejected & set(real.docs))


def test_every_indexed_document_admits(real):
    bad = {d: m.admits() for d, m in real.docs.items() if not m.admits()[0]}
    assert bad == {}


def test_all_documents_carry_a_verified_licence(real):
    from skyla.data import licenses as L
    for d, m in real.docs.items():
        lic = L.get(m.licence_id)
        assert lic.id != "UNKNOWN", d
        assert not lic.requires_review, d
        assert lic.rights.training_use, d


def test_english_query_finds_euclid(real):
    out = S.search(real, "equilateral triangle", limit=5)
    assert out.results
    assert any("euclid" in r.doc_id for r in out.results)


def test_biology_query_finds_biology(real):
    out = S.search(real, "photosynthesis", limit=5)
    assert out.results
    assert any("biology" in r.doc_id for r in out.results)


def test_japanese_query_retrieves_japanese_dialogue(real):
    # The tokenizer-contract bug: a whitespace-split query term could not match
    # an index built from character bigrams, so this returned nothing.
    out = S.search(real, "\u3053\u3093\u306b\u3061\u306f", limit=3)
    assert out.results
    assert any("japanese" in r.doc_id for r in out.results)


@pytest.mark.parametrize("query,needle", [
    ("\u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35", "thai"),
    ("\u4f60\u597d", "chinese"),
    ("\uc548\ub155\ud558\uc138\uc694", "korean"),
    ("\u05e9\u05dc\u05d5\u05dd", "hebrew"),
    ("\u0633\u0644\u0627\u0645", "persian"),  # سلام
])
def test_non_latin_queries_retrieve_their_own_language(real, query, needle):
    out = S.search(real, query, limit=3)
    assert out.results, f"{query!r} returned nothing"
    assert any(needle in r.doc_id for r in out.results), \
        f"{query!r} -> {[r.doc_id for r in out.results]}"


def test_language_filter_restricts_results(real):
    out = S.search(real, "hola lang:es", limit=5)
    for r in out.results:
        assert real.docs[r.doc_id].language == "es"


def test_domain_filter_restricts_results(real):
    out = S.search(real, "circle domain:mathematics", limit=5)
    assert out.results
    for r in out.results:
        assert real.docs[r.doc_id].domain == "mathematics"


def test_source_filter_restricts_results(real):
    out = S.search(real, "triangle source:src7-euclid-heath", limit=5)
    assert out.results
    for r in out.results:
        assert real.docs[r.doc_id].source_id == "src7-euclid-heath"


def test_impossible_filter_returns_nothing(real):
    out = S.search(real, "triangle lang:xx-not-a-language", limit=5)
    assert out.results == []


def test_negation_removes_documents(real):
    with_term = S.search(real, "circle", limit=10)
    without = S.search(real, "circle -congruent", limit=10)
    assert with_term.results
    for r in without.results:
        assert "congruent" not in real.index.chunk_text[r.ordn].lower()


def test_results_are_deterministic_across_calls(real):
    a = S.search(real, "natural selection", limit=8)
    b = S.search(real, "natural selection", limit=8)
    assert [r.chunk_id for r in a.results] == [r.chunk_id for r in b.results]
    assert [round(r.score, 6) for r in a.results] == [round(r.score, 6) for r in b.results]


def test_results_are_deduplicated(real):
    out = S.search(real, "evolution", limit=10)
    chunks = [r.chunk_id for r in out.results]
    assert len(chunks) == len(set(chunks)), "the same chunk returned twice"
    # No document may fill more than two slots.
    docs = [r.doc_id for r in out.results]
    from collections import Counter
    assert max(Counter(docs).values()) <= 2


def test_empty_query_returns_nothing_and_says_so(real):
    out = S.search(real, "   ", limit=5)
    assert out.results == []
    assert any("no searchable terms" in n for n in out.notes)


def test_phrase_search_requires_adjacency(real):
    adj = S.search(real, '"natural selection"', limit=5)
    assert adj.results
    for r in adj.results:
        assert "natural selection" in real.index.chunk_text[r.ordn].lower()


def test_phrase_with_no_occurrence_returns_nothing(real):
    # The corpus really does not contain this phrase. An earlier version of the
    # adjacency test deleted *every* phrase result, so "returns nothing" and
    # "the adjacency check is broken" looked identical; this pins the difference.
    out = S.search(real, '"element of geometrical exactness"', limit=5)
    assert out.results == []
    assert out.candidates > 0, "candidates existed but were correctly filtered"


def test_phrase_query_returns_fewer_candidates_than_free_terms(real):
    free = S.search(real, "natural selection", limit=5)
    strict = S.search(real, '"natural selection"', limit=5)
    assert len(strict.results) <= len(free.results)


def test_prefix_search_recovers_inflections(real):
    # A prefix-only query has no free terms. Before the fix it scored every
    # candidate at zero and returned nothing while reporting candidates.
    pre = S.search(real, "pref:equilater", limit=5)
    assert pre.results
    # The prefix is expanded against the vocabulary, so every result contains a
    # term beginning "equilater" -- matched as a word, not a substring. (A
    # substring assertion would also pass on "quadrilateral", which contains
    # "equilater" but is a different word; the term check is what the engine
    # actually guarantees.)
    from skyla.knowledge import text as T
    for r in pre.results:
        terms = T.terms(real.index.chunk_text[r.ordn])
        assert any(t.startswith("equilater") for t in terms)


def test_search_latency_is_bounded(real):
    # 2 CPU, no GPU. A query that takes seconds is a bug, not a slow machine.
    out = S.search(real, "the structure of the eukaryotic cell membrane", limit=10)
    assert out.elapsed_ms < 2000, out.elapsed_ms


def test_index_memory_is_reported_and_bounded(real):
    m = real.stats["index"]
    assert m["mb"] > 0
    assert m["bytes_per_chunk"] > 0
    # Documented budget: the index must stay well under available RAM (3.9 GB).
    assert m["mb"] < 300, m["mb"]


def test_chunk_statistics_are_reported(real):
    cs = real.stats["chunk_sizes"]
    assert cs["n_chunks"] == real.stats["n_chunks"]
    assert cs["words_median"] < cs["words_max"]


def test_language_coverage_counts_each_language(real):
    cov = real.coverage()
    assert len(cov["by_language"]) >= 25
    assert cov["by_language"]["en"] > 100
    # No fabricated equal coverage: the single-document languages are reported
    # as one, not smoothed away.
    assert min(cov["by_language"].values()) == 1
