"""Index construction, statistics, and the four ranking functions."""
from __future__ import annotations

import array

import pytest

from skyla.knowledge import chunk as C
from skyla.knowledge.retrieval import index as I
from skyla.knowledge.retrieval import query as Q
from skyla.knowledge.retrieval import score as S

DOCS = [
    ("a", "the triangle is equilateral and every triangle has three equal sides"),
    ("a", "a circle is described with centre a and distance ab"),
    ("b", "equal circles have equal radii and equal diameters everywhere"),
    ("c", "nothing here relates to geometry at all in any way whatsoever"),
]


def build():
    chunks = []
    for i, (d, t) in enumerate(DOCS):
        chunks.extend(C.chunk_document(d, t, "x.md"))
    return chunks, I.InvertedIndex().build(chunks)


def test_postings_are_sorted_and_lens_recorded():
    chunks, ix = build()
    assert ix.n_chunks == len(chunks)
    for term, p in ix.postings.items():
        assert list(p.chunks) == sorted(p.chunks), term
    assert len(ix.chunk_lens) == ix.n_chunks


def test_df_matches_manual_count():
    chunks, ix = build()
    # Count *terms*, not substrings: "circle" is not a term of a chunk that says
    # only "circles". The tokenizer is what defines this, so the test uses it too.
    from skyla.knowledge import text as T
    n = sum(1 for c in chunks if "circle" in T.terms(c.text))
    assert ix.df("circle") == n
    assert ix.df("circles") == sum(1 for c in chunks if "circles" in T.terms(c.text))
    assert ix.df("absent-term") == 0


def test_idf_is_non_negative_even_for_ubiquitous_terms():
    # The classic log((N-df+.5)/(df+.5)) form goes negative here; ours must not.
    chunks = []
    for i in range(6):
        chunks.extend(C.chunk_document(f"d{i}", "common word " * 30, "x.md"))
    ix = I.InvertedIndex().build(chunks)
    assert ix.idf("common") >= 0.0
    for term in ix.vocabulary():
        assert ix.idf(term) >= 0.0


def test_rarer_term_has_higher_idf():
    _, ix = build()
    assert ix.idf("triangle") >= ix.idf("circle") or ix.df("triangle") > ix.df("circle")


def test_tf_counts_occurrences():
    chunks, ix = build()
    ordn = next(i for i, c in enumerate(chunks) if "triangle" in c.text)
    assert ix.tf("triangle", ordn) >= 1
    assert ix.tf("absent", ordn) == 0


def test_positions_of_returns_int_positions():
    chunks, ix = build()
    ordn = next(i for i, c in enumerate(chunks) if "triangle" in c.text)
    pos = ix.positions_of("triangle", ordn)
    assert pos
    assert all(isinstance(p, int) for p in pos)


def test_single_occurrence_is_stored_as_scalar():
    # The memory optimisation: one position per chunk must not allocate an array.
    chunks, ix = build()
    p = ix.postings["diameters"]
    assert p.positions[0].__class__ is int


def test_multiple_occurrences_are_stored_as_array():
    chunks, ix = build()
    ordn = next(i for i, c in enumerate(chunks) if c.text.count("triangle") > 1)
    p = ix.postings["triangle"]
    slot = list(p.chunks).index(ordn)
    assert p.positions[slot].__class__ is array.array


def test_avg_len_is_positive():
    _, ix = build()
    assert ix.avg_len > 0


def test_memory_report_is_measured_and_consistent():
    _, ix = build()
    m = ix.memory_bytes()
    assert m["terms"] == len(ix.postings)
    assert m["chunks"] == ix.n_chunks
    assert m["bytes"] > 0
    assert m["bytes_per_chunk"] >= 1


def test_positions_double_cost_is_reported():
    chunks = []
    for i in range(30):
        chunks.extend(C.chunk_document(f"d{i}", "alpha beta gamma delta " * 12, "x.md"))
    with_pos = I.InvertedIndex(with_positions=True).build(chunks)
    without = I.InvertedIndex(with_positions=False).build(chunks)
    assert with_pos.memory_bytes()["bytes"] > without.memory_bytes()["bytes"]


@pytest.mark.parametrize("scorer", S.SCORERS)
def test_every_scorer_ranks_the_matching_chunk_first(scorer):
    chunks, ix = build()
    terms = S.query_terms("equilateral triangle")
    scores = [S.score(scorer, ix, terms, i)[0] for i in range(ix.n_chunks)]
    best = max(range(len(scores)), key=lambda i: scores[i])
    assert scores[best] > 0
    assert "equilateral" in chunks[best].text


@pytest.mark.parametrize("scorer", S.SCORERS)
def test_non_matching_chunk_scores_zero(scorer):
    chunks, ix = build()
    absent = next(i for i, c in enumerate(chunks) if "geometry" in c.text)
    terms = S.query_terms("equilateral triangle")
    assert S.score(scorer, ix, terms, absent)[0] == 0.0


def test_phrase_bonus_rewards_adjacency():
    # The two documents must have the same length so BM25's length normalization
    # is identical and the only difference is adjacency.
    chunks = []
    chunks.extend(C.chunk_document(
        "x", "alpha beta gamma delta epsilon zeta " * 8, "x.md"))
    chunks.extend(C.chunk_document(
        "y", "alpha zeta gamma epsilon beta delta " * 8, "x.md"))
    ix = I.InvertedIndex().build(chunks)
    terms = S.query_terms("alpha beta")
    adj, e_adj = S.phrase(ix, terms, 0)
    far, e_far = S.phrase(ix, terms, 1)
    assert e_adj["phrase_hits"] > 0
    assert adj > far


def test_bm25_explanation_is_populated():
    chunks, ix = build()
    ordn = next(i for i, c in enumerate(chunks) if "circle" in c.text)
    score, expl = S.bm25(ix, S.query_terms("circle"), ordn)
    assert score > 0
    assert "matched_terms" in expl
    assert "term_scores" in expl


def test_unknown_scorer_raises():
    _, ix = build()
    with pytest.raises(ValueError):
        S.score("magic", ix, ["x"], 0)


# -- query language -------------------------------------------------------

def test_query_parses_free_terms():
    q = Q.parse("euclid triangle")
    assert q.terms == ["euclid", "triangle"]


def test_query_parses_filters():
    q = Q.parse("circle domain:mathematics lang:en")
    assert q.filters["domain"] == {"mathematics"}
    assert q.filters["lang"] == {"en"}


def test_filter_comma_list_and_alias():
    q = Q.parse("x language:de,fr")
    assert q.filters["lang"] == {"de", "fr"}


def test_query_parses_phrase_and_negation():
    q = Q.parse('"equilateral triangle" -circle')
    assert q.phrases == ["equilateral triangle"]
    assert q.negations == ["circle"]


def test_query_parses_prefix():
    q = Q.parse("pref:equi")
    assert q.prefixes == ["equi"]


def test_unknown_field_is_treated_as_literal_terms():
    # `ratio:2` must not raise or be silently dropped.
    q = Q.parse("ratio:2 equal")
    assert "ratio:2" in q.terms


def test_empty_query_is_empty():
    assert Q.parse("   ").is_empty
    assert Q.parse("domain:science").is_empty
