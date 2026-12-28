"""Immutable dataset versions.

The requirement: "a commit, report or benchmark must never silently change a
dataset version." The tests below attack that from the directions a real change
would arrive from -- rebuild, overwrite, hand-edit, truncate.
"""
from __future__ import annotations

import json

import pytest

from skyla.data import dedupe, registry, splits
from skyla.data.registry import Record


def _build(records, src_registry, dataset="t", **kw):
    docs = [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]
    cl = dedupe.cluster_documents(docs)
    groups = {s.source_id: s.group_identity() for s in src_registry.all()}
    split = splits.partition(docs, cl, groups,
                             ratios=splits.Ratio(val=0.2, test=0.2,
                                                 protected=0.0))
    return registry.build(records, dataset=dataset,
                          source_registry=src_registry, split=split, **kw)


# ---------------------------------------------------------------------------
# content addressing
# ---------------------------------------------------------------------------

def test_version_id_derives_from_content(records, src_registry):
    a = _build(records, src_registry)
    b = _build(records, src_registry)
    assert a.version == b.version
    assert a.fingerprint == b.fingerprint


def test_changing_one_byte_changes_the_version(records, src_registry):
    a = _build(records, src_registry)
    records[0].text += " edited"
    b = _build(records, src_registry)
    assert a.version != b.version


def test_changing_the_split_changes_the_version(records, src_registry):
    """Same documents, different partition, is a different dataset."""
    docs = [dedupe.Doc(r.doc_id, r.text, r.source_id, r.path) for r in records]
    groups = {s.source_id: s.group_identity() for s in src_registry.all()}
    cl = dedupe.cluster_documents(docs)
    a = registry.build(records, dataset="t", source_registry=src_registry,
                       split=splits.partition(docs, cl, groups, seed=1))
    b = registry.build(records, dataset="t", source_registry=src_registry,
                       split=splits.partition(docs, cl, groups, seed=2))
    assert a.version != b.version


def test_source_binding_is_part_of_identity(records, src_registry):
    """Identical text from two origins is two datasets: licence and provenance differ."""
    import copy
    a = _build(copy.deepcopy(records), src_registry)
    mutated = copy.deepcopy(records)
    other = src_registry.all()[1].source_id
    mutated[0].source_id = other
    b = _build(mutated, src_registry)
    assert a.version != b.version


# ---------------------------------------------------------------------------
# refusal
# ---------------------------------------------------------------------------

def test_unregistered_source_is_refused(src_registry, records):
    records[0].source_id = "src-does-not-exist"
    with pytest.raises(registry.RegistryError, match="not registered"):
        _build(records, src_registry)


def test_ineligible_licence_is_refused(src_registry, records):
    records[0].licence_id = "UNKNOWN"
    with pytest.raises(registry.RegistryError, match="licence"):
        _build(records, src_registry)


def test_duplicate_doc_ids_are_refused(src_registry, records):
    records[1].doc_id = records[0].doc_id
    with pytest.raises(registry.RegistryError, match="duplicate"):
        _build(records, src_registry)


def test_empty_dataset_is_refused(src_registry):
    with pytest.raises(registry.RegistryError, match="no documents"):
        registry.build([], dataset="t", source_registry=src_registry)


# ---------------------------------------------------------------------------
# storage immutability
# ---------------------------------------------------------------------------

def test_store_and_load_roundtrip(records, src_registry, tmp_path):
    dv = _build(records, src_registry)
    path = registry.store(dv, root=tmp_path)
    back = registry.load(path)
    assert back.version == dv.version
    assert back.fingerprint == dv.fingerprint
    assert back.n_documents == dv.n_documents


def test_storing_the_same_version_twice_is_refused(records, src_registry, tmp_path):
    dv = _build(records, src_registry)
    registry.store(dv, root=tmp_path)
    with pytest.raises(registry.ImmutableVersionError):
        registry.store(dv, root=tmp_path)


def test_tampering_with_documents_is_detected(records, src_registry, tmp_path):
    dv = _build(records, src_registry)
    path = registry.store(dv, root=tmp_path)
    docs = path / "documents.jsonl"
    lines = docs.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["text"] += " injected"
    lines[0] = json.dumps(rec, sort_keys=True)
    docs.write_text("\n".join(lines) + "\n")
    with pytest.raises(registry.RegistryError, match="corrupt"):
        registry.load(path)


def test_tampering_with_the_manifest_is_detected(records, src_registry, tmp_path):
    dv = _build(records, src_registry)
    path = registry.store(dv, root=tmp_path)
    man = path / "manifest.json"
    d = json.loads(man.read_text())
    d["n_documents"] = 999
    man.write_text(json.dumps(d, indent=2, sort_keys=True))
    with pytest.raises(registry.RegistryError, match="corrupt"):
        registry.load(path)


def test_consistent_tampering_is_still_detected(records, src_registry, tmp_path):
    """Recomputing the checksum does not launder a changed dataset.

    The fingerprint is derived from content, so a rewritten documents.jsonl
    with a matching checksums.txt still fails: the manifest's recorded
    fingerprint no longer describes the documents present.
    """
    from skyla.data.ids import sha256_file
    dv = _build(records, src_registry)
    path = registry.store(dv, root=tmp_path)
    docs = path / "documents.jsonl"
    lines = docs.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["text"] += " injected"
    lines[0] = json.dumps(rec, sort_keys=True)
    docs.write_text("\n".join(lines) + "\n")

    sums = {}
    for name in ("manifest.json", "documents.jsonl", "quality.json", "split.json"):
        f = path / name
        if f.exists():
            sums[name] = sha256_file(f)
    (path / "checksums.txt").write_text(
        "".join(f"{v}  {k}\n" for k, v in sorted(sums.items())))

    with pytest.raises(registry.RegistryError, match="fingerprint"):
        registry.load(path)


def test_list_versions_reports_stored_versions(records, src_registry, tmp_path):
    dv = _build(records, src_registry)
    registry.store(dv, root=tmp_path)
    listed = registry.list_versions(tmp_path)
    assert [v["version"] for v in listed] == [dv.version]


def test_list_versions_is_empty_for_a_missing_root(tmp_path):
    assert registry.list_versions(tmp_path / "nope") == []


# ---------------------------------------------------------------------------
# quality is attached, not optional
# ---------------------------------------------------------------------------

def test_quality_report_is_recorded_with_the_version(records, src_registry):
    dv = _build(records, src_registry)
    assert dv.quality["composite"]["status"] == "SCORED"
    names = {d["dimension"] for d in dv.quality["dimensions"]}
    assert "technical_accuracy" in names and "domain_expertise" in names
    for d in dv.quality["dimensions"]:
        if d["dimension"] in ("technical_accuracy", "domain_expertise"):
            assert d["status"] == "NOT_ASSESSED"


def test_manifest_never_contains_document_text(records, src_registry):
    """Text lives in documents.jsonl; the manifest carries hashes."""
    dv = _build(records, src_registry)
    blob = json.dumps(dv.manifest())
    assert records[0].text[:40] not in blob
    assert all(d["text_sha256"] for d in dv.manifest()["documents"])
