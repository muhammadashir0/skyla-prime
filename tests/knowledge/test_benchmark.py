"""Benchmark integrity and metric correctness.

The metric tests use hand-computed values, because a metric that is wrong is
worse than no metric -- it makes the system look measured.
"""
from __future__ import annotations

import math

import pytest

from skyla.knowledge.eval import benchmark as B


# -- metric arithmetic ----------------------------------------------------

def test_recall_counts_relevant_hits_only():
    ranked = ["a", "b", "c", "d"]
    rel = {"b", "d", "z"}
    assert B.recall_at_k(ranked, rel, 4) == pytest.approx(2 / 3)
    assert B.recall_at_k(ranked, rel, 1) == 0.0
    assert B.recall_at_k(ranked, set(), 4) == 0.0


def test_precision_denominates_on_k_not_on_returned_items():
    # Standard IR convention: precision@5 with 2 results is 0/5, not 0/2.
    assert B.precision_at_k(["a", "b"], {"a"}, 5) == pytest.approx(1 / 5)
    assert B.precision_at_k(["a", "b"], {"a"}, 1) == pytest.approx(1.0)


def test_reciprocal_rank_uses_first_hit():
    assert B.reciprocal_rank(["x", "y", "hit"], {"hit"}) == pytest.approx(1 / 3)
    assert B.reciprocal_rank(["hit"], {"hit"}) == pytest.approx(1.0)
    assert B.reciprocal_rank(["x"], {"hit"}) == 0.0


def test_dcg_matches_hand_computation():
    # grades 2,0,1 -> (2^2-1)/log2(2) + 0 + (2^1-1)/log2(4)
    assert B.dcg([2, 0, 1]) == pytest.approx(3 / 1 + 1 / 2)


def test_ndcg_is_one_for_a_perfect_ordering():
    ranked = ["a", "b", "c"]
    grades = {"a": 2, "b": 1, "c": 0}
    assert B.ndcg_at_k(ranked, grades, 3) == pytest.approx(1.0)


def test_ndcg_penalises_a_reversed_ordering():
    grades = {"a": 2, "b": 1, "c": 0}
    good = B.ndcg_at_k(["a", "b", "c"], grades, 3)
    bad = B.ndcg_at_k(["c", "b", "a"], grades, 3)
    assert bad < good


def test_ndcg_deduplicates_repeated_documents():
    # Returning the same document five times must not beat returning five
    # distinct relevant ones.
    grades = {"a": 2, "b": 2, "c": 2}
    repeated = B.ndcg_at_k(["a", "a", "a", "a", "a"], grades, 5)
    distinct = B.ndcg_at_k(["a", "b", "c"], grades, 5)
    assert repeated <= distinct
    assert repeated == pytest.approx(B.ndcg_at_k(["a"], grades, 5) * 1.0, rel=0.5)


def test_average_precision_hand_check():
    ranked = ["hit", "x", "hit2"]
    rel = {"hit", "hit2"}
    # (1/1 + 2/3) / 2
    assert B.average_precision(ranked, rel) == pytest.approx((1.0 + 2 / 3) / 2)


def test_average_precision_with_no_relevant_items_is_zero():
    assert B.average_precision(["a"], set()) == 0.0


# -- benchmark integrity --------------------------------------------------

def test_benchmark_file_loads():
    bench = B.load()
    assert len(bench) >= 20
    assert bench.version
    assert "NOT human-expert" in bench.provenance


def test_every_judgement_names_a_document():
    for q in B.load().queries:
        for j in q.judgements:
            assert j.doc_id and "#" in j.doc_id, q.qid
            assert j.grade in (1, 2), (q.qid, j.grade)


def test_query_ids_are_unique():
    ids = [q.qid for q in B.load().queries]
    assert len(ids) == len(set(ids))


def test_abstention_queries_have_no_judgements():
    for q in B.load().queries:
        if q.expect_abstain:
            assert q.judgements == [], q.qid


def test_benchmark_is_not_under_datasets():
    # Structural isolation: nothing in skyla/data may read the benchmark, and a
    # benchmark inside datasets/ could be ingested by the corpus builder.
    path = B.QUERIES_PATH
    assert "skyla/knowledge/eval" in str(path).replace("\\", "/")
    assert "datasets" not in str(path).replace("\\", "/")


def test_graded_and_ungraded_queries_are_both_present():
    bench = B.load()
    assert any(q.judgements for q in bench.queries)
    assert any(not q.judgements for q in bench.queries), \
        "abstention cases need ungraded queries"


def test_judgements_span_multiple_domains():
    domains = {q.domain for q in B.load().queries}
    assert {"mathematics", "science", "multilingual"} <= domains


def test_deliberate_unknown_terms_are_actually_absent(real):
    bench = B.load()
    checked = 0
    for q in bench.queries:
        for term in q.unknown_terms:
            assert real.index.df(term) == 0, (q.qid, term)
            checked += 1
    assert checked > 0


def test_benchmark_isolation_check_passes(real):
    report = B.assert_not_in_corpus(B.load(), real)
    assert report["ok"]
    assert report["leakage"] == []


def test_title_overlap_is_reported_not_hidden(real):
    report = B.assert_not_in_corpus(B.load(), real)
    assert "title_overlap_rate" in report
    assert 0.0 <= report["title_overlap_rate"] <= 1.0


def test_no_data_module_reads_the_benchmark_directory():
    """Structural isolation: verify the dependency direction, not just intent."""
    import pathlib
    data_dir = pathlib.Path("skyla/data")
    offenders = []
    for f in data_dir.rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        if "knowledge/eval" in text or "eval.queries" in text:
            offenders.append(str(f))
    assert offenders == [], f"data modules reference the benchmark: {offenders}"


def test_benchmark_queries_are_not_in_any_dataset_file():
    """No benchmark *query* may be stored as a document in the datasets.

    A substring check is the wrong test and fails on this corpus for an
    instructive reason: three queries are the *titles* of the documents they
    should retrieve.

        "dna replication and the cell cycle" -> a chapter with that heading
        "chinese remainder theorem"          -> a module's docstring opening

    Those documents belong in the corpus; that is what makes the query
    answerable. What must never happen is a benchmark query being stored as a
    standalone document, or a document consisting solely of benchmark text.

    So the test compares the *document ids and titles* the datasets record
    against the query list, and separately checks that no stored document's text
    is essentially a query.
    """
    import json
    import pathlib
    bench = json.loads(B.QUERIES_PATH.read_text())["queries"]
    queries = {q["query"].lower().strip() for q in bench}

    corpus_paths = list(pathlib.Path("datasets").rglob("documents.jsonl"))
    if not corpus_paths:
        pytest.skip("datasets not present")

    leaked = []
    title_overlap = []
    for path in corpus_paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            text = (rec.get("text") or "").lower().strip()
            doc_id = (rec.get("doc_id") or "").lower()
            # Leakage: a stored document IS a benchmark query, or its id names one.
            if text in queries:
                leaked.append((str(path), rec.get("doc_id")))
            for q in queries:
                if len(q) >= 20 and q in doc_id:
                    leaked.append((str(path), rec.get("doc_id"), q))
                elif len(q) >= 20 and q in text and len(text) < len(q) * 3:
                    leaked.append((str(path), rec.get("doc_id"), q))
                elif len(q) >= 20 and q in text:
                    title_overlap.append((rec.get("doc_id"), q))

    assert leaked == [], f"benchmark query stored as a document: {leaked}"
    # Title overlap is expected and is reported by the evaluation, not an error.
    assert isinstance(title_overlap, list)
