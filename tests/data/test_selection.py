"""Selecting a trainable subset: excluded documents carry their reasons."""
from __future__ import annotations

import pytest

from skyla.data import dedupe, holdout, registry, review, selection, splits
from skyla.data.registry import Record

FIXTURE = "# config\npassword = notarealpassword9\n"


def _dataset(src_registry, records):
    docs = [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]
    cl = dedupe.cluster_documents(docs)
    groups = {s.source_id: s.group_identity() for s in src_registry.all()}
    split = splits.partition(docs, cl, groups,
                             ratios=splits.Ratio(val=0.2, test=0.2, protected=0.0))
    return registry.build(records, dataset="t", source_registry=src_registry,
                          split=split)


def test_clean_dataset_selects_the_whole_partition(records, src_registry):
    dv = _dataset(src_registry, records)
    sel = selection.select(dv, partition="train",
                           holdouts=holdout.HoldoutRegistry(autoload=False),
                           reviews=review.ReviewRegistry(autoload=False))
    assert sel.n_selected == len(dv.split.partition_ids("train"))
    assert sel.n_selected > 0


def test_documents_outside_the_partition_are_excluded(records, src_registry):
    dv = _dataset(src_registry, records)
    sel = selection.select(dv, partition="train",
                           holdouts=holdout.HoldoutRegistry(autoload=False),
                           reviews=review.ReviewRegistry(autoload=False))
    assert len(sel.excluded.get("not_in_partition", [])) == (
        dv.n_documents - sel.n_selected)


def test_protected_documents_are_excluded_by_id(records, src_registry, tmp_path):
    dv = _dataset(src_registry, records)
    train_ids = dv.split.partition_ids("train")
    target = next(r for r in dv.records if r.doc_id == train_ids[0])
    hs = holdout.HoldoutRegistry(tmp_path / "h.json", autoload=False)
    hs.register(holdout.ProtectedSet(
        name="bench", purpose="test",
        documents=[holdout.ProtectedDoc(doc_id=target.doc_id,
                                        text_sha256=holdout.sha256_text(target.text))],
        dataset_version="other"))
    sel = selection.select(dv, partition="train", holdouts=hs,
                           reviews=review.ReviewRegistry(autoload=False))
    assert target.doc_id not in sel.doc_ids
    assert target.doc_id in sel.excluded["protected_benchmark"]


def test_protected_documents_are_excluded_by_content(records, src_registry, tmp_path):
    dv = _dataset(src_registry, records)
    train_ids = dv.split.partition_ids("train")
    target = next(r for r in dv.records if r.doc_id == train_ids[0])
    hs = holdout.HoldoutRegistry(tmp_path / "h.json", autoload=False)
    hs.register(holdout.ProtectedSet(
        name="bench", purpose="test",
        documents=[holdout.ProtectedDoc(doc_id="different-id",
                                        text_sha256=holdout.sha256_text(target.text))],
        dataset_version="other"))
    sel = selection.select(dv, partition="train", holdouts=hs,
                           reviews=review.ReviewRegistry(autoload=False))
    assert target.doc_id in sel.excluded["protected_benchmark"]


def test_unreviewed_quarantine_is_excluded(src_registry):
    rs = [Record(doc_id=f"d{i}", source_id=src_registry.all()[0].source_id,
                 path=f"f{i}.py", licence_id="MIT",
                 text=(FIXTURE if i == 3 else f"def f{i}():\n    return {i}\n"))
          for i in range(12)]
    dv = _dataset(src_registry, rs)
    flagged = [r for r in dv.records if r.text == FIXTURE]
    assert flagged, "fixture document is missing"
    part = _partition_of(dv, flagged[0].doc_id)
    sel = selection.select(dv, partition=part,
                           holdouts=holdout.HoldoutRegistry(autoload=False),
                           reviews=review.ReviewRegistry(autoload=False))
    assert flagged[0].doc_id in sel.excluded.get("unreviewed_quarantine", []), \
        "a quarantined document was selectable without a review"


def _partition_of(dv, doc_id):
    return next(a.partition for a in dv.split.assignments if a.doc_id == doc_id)


def test_accepted_review_makes_it_selectable(src_registry, tmp_path):
    rs = [Record(doc_id=f"d{i}", source_id=src_registry.all()[0].source_id,
                 path=f"f{i}.py", licence_id="MIT",
                 text=(FIXTURE if i == 3 else f"def f{i}():\n    return {i}\n"))
          for i in range(12)]
    dv = _dataset(src_registry, rs)
    target = next(r for r in dv.records if r.text == FIXTURE)
    reg = review.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(review.ReviewRecord(
        doc_id=target.doc_id, text_sha256=holdout.sha256_text(target.text),
        disposition=review.Disposition.ACCEPTED, reviewer="reviewer",
        rationale="placeholder value in a documentation example"))
    part = _partition_of(dv, target.doc_id)
    sel = selection.select(dv, partition=part,
                           holdouts=holdout.HoldoutRegistry(autoload=False),
                           reviews=reg)
    assert target.doc_id in sel.doc_ids


def test_rejected_review_keeps_it_out(src_registry, tmp_path):
    rs = [Record(doc_id=f"d{i}", source_id=src_registry.all()[0].source_id,
                 path=f"f{i}.py", licence_id="MIT",
                 text=(FIXTURE if i == 3 else f"def f{i}():\n    return {i}\n"))
          for i in range(12)]
    dv = _dataset(src_registry, rs)
    target = next(r for r in dv.records if r.text == FIXTURE)
    reg = review.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(review.ReviewRecord(
        doc_id=target.doc_id, text_sha256=holdout.sha256_text(target.text),
        disposition=review.Disposition.REJECTED, reviewer="reviewer",
        rationale="live credential in a committed example, must be removed"))
    part = _partition_of(dv, target.doc_id)
    sel = selection.select(dv, partition=part,
                           holdouts=holdout.HoldoutRegistry(autoload=False),
                           reviews=reg)
    assert target.doc_id not in sel.doc_ids
    assert target.doc_id in sel.excluded["rejected_by_review"]


def test_selection_fingerprint_is_content_derived(records, src_registry):
    dv = _dataset(src_registry, records)
    hs = holdout.HoldoutRegistry(autoload=False)
    rs = review.ReviewRegistry(autoload=False)
    a = selection.select(dv, partition="train", holdouts=hs, reviews=rs)
    b = selection.select(dv, partition="train", holdouts=hs, reviews=rs)
    assert a.fingerprint() == b.fingerprint()
    assert a.selection_id().startswith("sel-")


def test_empty_selection_is_refused(records, src_registry, tmp_path):
    dv = _dataset(src_registry, records)
    hs = holdout.HoldoutRegistry(tmp_path / "h.json", autoload=False)
    hs.register(holdout.ProtectedSet(
        name="all", purpose="test",
        documents=[holdout.ProtectedDoc(doc_id=r.doc_id,
                                        text_sha256=holdout.sha256_text(r.text))
                   for r in dv.records], dataset_version=dv.version))
    sel = selection.select(dv, partition="train", holdouts=hs,
                           reviews=review.ReviewRegistry(autoload=False))
    with pytest.raises(ValueError, match="empty"):
        selection.assert_selected(sel)


def test_unsplit_dataset_cannot_be_selected(src_registry, records):
    dv = registry.build(records, dataset="t", source_registry=src_registry,
                        split=None)
    with pytest.raises(ValueError, match="no split"):
        selection.select(dv)
