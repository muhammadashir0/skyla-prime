"""Exact and near-duplicate detection, with the parameters pinned.

The MinHash/LSH implementation here exists because `datasketch` is not
installable in the target environment. A hand-rolled approximate index is only
trustworthy if its parameters and its failure modes are stated, so both are
asserted.
"""
from __future__ import annotations

import pytest

from skyla.data import dedupe


def _d(i, text=None):
    return dedupe.Doc(f"d{i}", text or f"document {i} with unique content {i * 17}",
                      "s1")


def test_parameters_are_the_documented_ones():
    assert dedupe.SHINGLE_K == 5
    assert dedupe.NUM_PERM == 128
    assert dedupe.BANDS == 32
    assert dedupe.ROWS_PER_BAND == 4
    assert dedupe.NEAR_DUPLICATE_THRESHOLD == 0.80


def test_identical_documents_cluster():
    a = _d(0, "identical body text repeated for shingling purposes " * 10)
    b = _d(1, a.text)
    clusters = dedupe.cluster_documents([a, b])
    sizes = sorted(c.size for c in clusters)
    assert sizes == [2]


def test_distinct_documents_stay_separate():
    docs = [_d(i) for i in range(10)]
    clusters = dedupe.cluster_documents(docs)
    assert all(c.size == 1 for c in clusters)
    assert len(clusters) == 10


def test_near_duplicate_above_threshold_clusters():
    body = " ".join(f"Sentence {i} explains rule {i * 7} clearly." for i in range(60))
    a = _d(0, body)
    b = _d(1, body + " One differing remark.")
    clusters = dedupe.cluster_documents([a, b])
    assert any(c.size == 2 for c in clusters)


def test_below_threshold_does_not_cluster():
    """A short, partly shared passage is not a near-duplicate."""
    a = _d(0, "short shared opening sentence about systems. " + "alpha " * 30)
    b = _d(1, "short shared opening sentence about systems. " + "omega " * 30)
    clusters = dedupe.cluster_documents([a, b])
    assert all(c.size == 1 for c in clusters)


def test_clustering_is_transitive():
    body = " ".join(f"Clause {i} states requirement {i * 3} in detail." for i in range(80))
    a = _d(0, body)
    b = _d(1, body + " Extra one.")
    c = _d(2, body + " Extra two.")
    clusters = dedupe.cluster_documents([a, b, c])
    big = [x for x in clusters if x.size > 1]
    assert big, "transitive chain should merge"
    assert big[0].size == 3


def test_every_document_appears_in_exactly_one_cluster():
    docs = [_d(i) for i in range(12)] + [_d(12, _d(0).text)]
    clusters = dedupe.cluster_documents(docs)
    seen = [d for c in clusters for d in c.doc_ids]
    assert sorted(seen) == sorted(d.doc_id for d in docs)


def test_cluster_ids_are_stable():
    docs = [_d(i) for i in range(5)] + [_d(5, _d(0).text)]
    a = dedupe.cluster_documents(docs)
    b = dedupe.cluster_documents(list(reversed(docs)))
    assert {c.cluster_id for c in a} == {c.cluster_id for c in b}


def test_duplication_report_measures_redundancy():
    body = "repeatable body content for measuring redundancy " * 20
    docs = [_d(0, body), _d(1, body), _d(2, "completely separate text " * 20)]
    clusters = dedupe.cluster_documents(docs)
    rep = dedupe.duplication_report(docs, clusters)
    assert 0.0 < rep["redundant_fraction"] < 1.0
    assert rep["n_documents"] == 3


def test_no_duplicates_reports_zero_redundancy():
    docs = [_d(i) for i in range(6)]
    rep = dedupe.duplication_report(docs, dedupe.cluster_documents(docs))
    assert rep["redundant_fraction"] == 0.0


def test_empty_input_is_handled():
    assert dedupe.cluster_documents([]) == []
    assert dedupe.duplication_report([], [])["redundant_fraction"] == 0.0
