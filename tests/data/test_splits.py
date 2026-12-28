"""Leak-resistant partitioning.

Milestone 4's defect was a split that looked fine: a contiguous 92/8 cut over
one concatenated corpus. Every document in the "held out" region was drawn from
the same repository as the training text, and 99% of it was present in training.

These tests assert the properties that would have caught it:

  * a duplicate cannot straddle a partition, by id or by near-duplicate;
  * a source group is not shared between training and evaluation under the
    disjoint strategy;
  * the audit reports what the split actually did, including when it is weak;
  * the same inputs and seed always produce the same split.
"""
from __future__ import annotations

import pytest

from skyla.data import dedupe, splits


def _docs(n: int, groups: list[str], text=None):
    ds = []
    for i in range(n):
        body = (text(i) if text else
                f"Unique body {i}: component {i} has property {i * 7}.")
        ds.append(dedupe.Doc(f"d{i:03d}", body, groups[i % len(groups)]))
    return ds


# ---------------------------------------------------------------------------
# duplicates
# ---------------------------------------------------------------------------

def test_exact_duplicates_never_straddle_partitions():
    ds = _docs(10, ["g1"])
    ds[7].text = ds[2].text
    clusters = dedupe.cluster_documents(ds)
    groups = {d.source_id: d.source_id for d in ds}
    m = splits.partition(ds, clusters, groups, ratios=splits.Ratio(
        val=0.2, test=0.2, protected=0.0))
    parts = {a.doc_id: a.partition for a in m.assignments}
    assert parts["d002"] == parts["d007"], "exact duplicates were split apart"


def _near_duplicate_pair():
    """Two long documents differing by one clause: ~0.99 Jaccard.

    Deliberately built from *long* text. A short pair of repetitive paragraphs
    lands below the 0.80 threshold and would not be a near-duplicate at all;
    using one as a fixture would assert a property the detector never claimed.
    """
    body = " ".join(f"Sentence {i} describes behaviour {i * 13} in module {i % 9}."
                    for i in range(60))
    return body, body + " One extra closing remark differs."


def test_near_duplicates_never_straddle_partitions():
    a, b = _near_duplicate_pair()
    ds = _docs(8, ["g1"])
    ds[0].text = a
    ds[5].text = b
    clusters = dedupe.cluster_documents(ds)
    assert any(c.size >= 2 for c in clusters), "fixture is not a near-duplicate"
    groups = {d.source_id: d.source_id for d in ds}
    m = splits.partition(ds, clusters, groups,
                         ratios=splits.Ratio(val=0.2, test=0.2, protected=0.0))
    parts = {a_.doc_id: a_.partition for a_ in m.assignments}
    assert parts["d000"] == parts["d005"], "near-duplicates were split apart"


def test_cluster_identity_is_recorded_for_every_document():
    ds = _docs(6, ["g1"])
    clusters = dedupe.cluster_documents(ds)
    m = splits.partition(ds, clusters, {d.source_id: d.source_id for d in ds})
    assert all(a.cluster_id for a in m.assignments)
    assert len(m.assignments) == len(ds)


# ---------------------------------------------------------------------------
# source groups
# ---------------------------------------------------------------------------

def test_source_disjoint_strategy_keeps_whole_origins_apart():
    ds = _docs(40, ["g1", "g2", "g3", "g4"])
    clusters = dedupe.cluster_documents(ds)
    m = splits.partition(ds, clusters, {d.source_id: d.source_id for d in ds})
    assert m.strategy == "source_group"
    assert m.leakage["source_disjoint"] is True
    assert not m.leakage["source_groups_spanning_partitions"]

    train = set(m.partition_sources("train"))
    for part in ("val", "test"):
        assert not (train & set(m.partition_sources(part)))


def test_weak_strategy_declares_itself_weak():
    """Two origins cannot populate four partitions without sharing one."""
    ds = _docs(20, ["g1", "g2"])
    clusters = dedupe.cluster_documents(ds)
    m = splits.partition(ds, clusters, {d.source_id: d.source_id for d in ds})
    assert m.strategy == "cluster_cell"
    assert m.leakage["source_disjoint"] is False
    assert any("NOT source-group disjoint" in n for n in m.notes)


def test_split_records_its_strategy_in_the_manifest():
    ds = _docs(40, ["g1", "g2", "g3", "g4"])
    m = splits.partition(ds, dedupe.cluster_documents(ds),
                         {d.source_id: d.source_id for d in ds})
    assert m.as_dict()["strategy"] == m.strategy


# ---------------------------------------------------------------------------
# protected holdout
# ---------------------------------------------------------------------------

def test_protected_documents_are_reserved():
    ds = _docs(30, ["g1", "g2", "g3", "g4"])
    clusters = dedupe.cluster_documents(ds)
    m = splits.partition(ds, clusters, {d.source_id: d.source_id for d in ds},
                         protected_doc_ids=["d000", "d001"])
    protected = set(m.partition_ids("protected"))
    assert {"d000", "d001"} <= protected
    assert not m.leakage["protected_documents_outside_protected"]


def test_protected_document_drags_its_duplicate_with_it():
    """Otherwise the near-duplicate stays in training and protection is a word."""
    ds = _docs(20, ["g1", "g2", "g3", "g4"])
    ds[5].text = ds[0].text
    clusters = dedupe.cluster_documents(ds)
    m = splits.partition(ds, clusters, {d.source_id: d.source_id for d in ds},
                         protected_doc_ids=["d000"])
    parts = {a.doc_id: a.partition for a in m.assignments}
    assert parts["d000"] == "protected"
    # The twin sits under a different origin, so cell-level protection alone
    # would have left it in training. Cluster-level protection is what catches it.
    assert parts["d005"] == "protected", \
        "an identical copy under another origin escaped protection"
    assert not m.leakage["protected_documents_outside_protected"]


# ---------------------------------------------------------------------------
# determinism and audit
# ---------------------------------------------------------------------------

def test_same_seed_same_split():
    ds = _docs(30, ["g1", "g2", "g3", "g4"])
    cl = dedupe.cluster_documents(ds)
    g = {d.source_id: d.source_id for d in ds}
    a = splits.partition(ds, cl, g, seed=1337)
    b = splits.partition(ds, cl, g, seed=1337)
    assert a.split_id == b.split_id
    assert a.fingerprint() == b.fingerprint()


def test_different_seed_different_split():
    ds = _docs(40, ["g1", "g2", "g3", "g4"])
    cl = dedupe.cluster_documents(ds)
    g = {d.source_id: d.source_id for d in ds}
    assert (splits.partition(ds, cl, g, seed=1).fingerprint() !=
            splits.partition(ds, cl, g, seed=2).fingerprint())


def test_every_document_assigned_exactly_once():
    ds = _docs(25, ["g1", "g2", "g3", "g4"])
    m = splits.partition(ds, dedupe.cluster_documents(ds),
                         {d.source_id: d.source_id for d in ds})
    ids = [a.doc_id for a in m.assignments]
    assert sorted(ids) == sorted(d.doc_id for d in ds)
    assert not m.leakage["duplicate_assignments"]


def test_empty_partition_is_reported_not_hidden():
    ds = _docs(8, ["g1", "g2", "g3", "g4"])
    m = splits.partition(ds, dedupe.cluster_documents(ds),
                         {d.source_id: d.source_id for d in ds},
                         ratios=splits.Ratio(val=0.25, test=0.25, protected=0.25))
    empty = [p for p, c in m.counts().items() if c == 0]
    if empty:
        assert any(p in n for n in m.notes for p in empty), \
            "an empty partition must be explained in the notes"


def test_ratios_that_leave_no_training_data_are_refused():
    with pytest.raises(splits.SplitError):
        splits.Ratio(val=0.5, test=0.5, protected=0.0).validate()


def test_ratio_bounds_are_enforced():
    with pytest.raises(splits.SplitError):
        splits.Ratio(val=1.5).validate()
    with pytest.raises(splits.SplitError):
        splits.Ratio(val=-0.1).validate()


def test_verify_against_detects_a_foreign_manifest():
    ds = _docs(10, ["g1", "g2"])
    cl = dedupe.cluster_documents(ds)
    m = splits.partition(ds, cl, {d.source_id: d.source_id for d in ds})
    other = _docs(10, ["g1", "g2"], text=lambda i: f"completely different {i}")
    problems = splits.verify_against(m, other, dedupe.cluster_documents(other))
    assert problems, "a split applied to a different corpus must be refused"


def test_verify_against_detects_changed_content_with_identical_ids():
    """The dangerous case: right ids, different bytes.

    This is what a silent re-freeze produces, and it is invisible to a check
    that only compares document ids.
    """
    ds = _docs(10, ["g1", "g2"])
    cl = dedupe.cluster_documents(ds)
    m = splits.partition(ds, cl, {d.source_id: d.source_id for d in ds})
    mutated = [dedupe.Doc(d.doc_id, d.text + " edited", d.source_id)
               for d in ds]
    problems = splits.verify_against(m, mutated, cl)
    assert any("different content" in p for p in problems)


def test_verify_against_accepts_the_original_corpus():
    ds = _docs(10, ["g1", "g2"])
    cl = dedupe.cluster_documents(ds)
    m = splits.partition(ds, cl, {d.source_id: d.source_id for d in ds})
    assert splits.verify_against(m, ds, cl) == []


def test_partition_manifest_records_groups_per_partition():
    ds = _docs(40, ["g1", "g2", "g3", "g4"])
    m = splits.partition(ds, dedupe.cluster_documents(ds),
                         {d.source_id: d.source_id for d in ds})
    pm = m.partition_manifest()
    assert pm["train"]["source_groups"]
    for part in pm.values():
        assert part["doc_ids_sha256"], "partition content hash is required"
