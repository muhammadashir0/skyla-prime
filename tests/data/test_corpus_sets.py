"""Frozen constituents, declared weights, and honest realised shares."""
from __future__ import annotations

import json

import pytest

from skyla.data import corpus_sets as CS
from skyla.data import registry
from skyla.data.registry import Record
from skyla.data.sources import internal_sources


def _build(tmp_path, n, prefix, dataset):
    """Build a tiny stored dataset version."""
    src = internal_sources().all()[0]
    recs = [Record(doc_id=f"{prefix}{i}", source_id=src.source_id,
                   path=f"{prefix}{i}.py", licence_id="MIT",
                   text=(f"def {prefix}{i}():\n    return {i}\n" * 6))
            for i in range(n)]
    dv = CS._split_and_build(recs, dataset=dataset, src_registry=internal_sources(),
                             seed=7, ratios=CS.Ratio(val=0.2, test=0.2,
                                                     protected=0.0))
    registry.store(dv, root=tmp_path / "datasets")
    return registry.load(tmp_path / "datasets" / dv.dataset / dv.version)


# ---------------------------------------------------------------------------
# weights
# ---------------------------------------------------------------------------

def test_weights_accept_a_mapping_by_dataset_name(tmp_path):
    a = _build(tmp_path, 4, "a", "skyla-alpha")
    b = _build(tmp_path, 4, "b", "skyla-beta")
    out = CS.normalise_weights({"alpha": 0.7, "beta": 0.3}, [a, b])
    assert out == [0.7, 0.3]


def test_weights_accept_a_mapping_by_full_version(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-alpha")
    out = CS.normalise_weights({a.version: 1.0}, [a])
    assert out == [1.0]


def test_weights_match_a_hyphen_delimited_segment(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-not-programming")
    assert CS.normalise_weights({"programming": 1.0}, [a]) == [1.0]


def test_weights_reject_a_key_that_is_only_a_substring(tmp_path):
    """`program` must not match `skyla-programming-<hash>`."""
    a = _build(tmp_path, 3, "a", "skyla-programming")
    with pytest.raises(CS.CorpusSetError, match="no declared weight"):
        CS.normalise_weights({"program": 1.0}, [a])


def test_weights_of_the_wrong_length_are_refused(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-alpha")
    b = _build(tmp_path, 3, "b", "skyla-beta")
    with pytest.raises(CS.CorpusSetError, match="weights were declared"):
        CS.normalise_weights([1.0], [a, b])


def test_unmatched_weight_keys_are_refused(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-alpha")
    with pytest.raises(CS.CorpusSetError, match="match no constituent"):
        CS.normalise_weights({"alpha": 1.0, "telepathy": 0.5}, [a])


# ---------------------------------------------------------------------------
# combining
# ---------------------------------------------------------------------------

def test_combine_records_every_constituent_exactly(tmp_path):
    a = _build(tmp_path, 4, "a", "skyla-alpha")
    b = _build(tmp_path, 5, "b", "skyla-beta")
    dv = CS.combine([a, b], dataset="skyla-combined-m6",
                    weights={"alpha": 0.5, "beta": 0.5},
                    src_registry=internal_sources())
    rows = dv.quality["mix"]["constituents"]
    assert [r["version"] for r in rows] == [a.version, b.version]
    assert [r["fingerprint"] for r in rows] == [a.fingerprint, b.fingerprint]
    assert sum(r["n_documents"] for r in rows) == dv.n_documents


def test_declared_weight_and_realised_share_are_both_reported(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-alpha")
    b = _build(tmp_path, 9, "b", "skyla-beta")
    dv = CS.combine([a, b], dataset="skyla-combined-m6",
                    weights={"alpha": 0.5, "beta": 0.5},
                    src_registry=internal_sources())
    rows = dv.quality["mix"]["constituents"]
    assert all(r["weight"] == 0.5 for r in rows)
    assert rows[0]["realised_byte_share"] != rows[1]["realised_byte_share"], \
        "equal weights over unequal sizes must not report equal realised shares"
    assert abs(sum(r["realised_byte_share"] for r in rows) - 1.0) < 1e-5


def test_combine_dedupes_across_constituents(tmp_path):
    a = _build(tmp_path, 4, "a", "skyla-alpha")
    b = _build(tmp_path, 4, "b", "skyla-beta")
    # Forge an overlap: same text, different doc id.
    overlap = registry.Record(
        doc_id="beta#dup", source_id=a.records[0].source_id,
        path="dup.py", licence_id="MIT", text=a.records[0].text)
    b2 = registry.DatasetVersion(
        dataset="skyla-beta-dup", version="skyla-beta-dup-0000",
        fingerprint="dupfingerprint", records=list(b.records) + [overlap],
        split=None, source_manifest=b.source_manifest,
        licence_manifest=b.licence_manifest)
    dv = CS.combine([a, b2], dataset="skyla-combined-m6",
                    weights={"alpha": 0.5, "beta": 0.5},
                    src_registry=internal_sources())
    seen = [registry.sha256_text(r.text) for r in dv.records]
    assert len(seen) == len(set(seen))
    assert len(dv.records) == 8, "the overlap must be removed, not duplicated"


def test_combine_refuses_zero_datasets():
    with pytest.raises(CS.CorpusSetError, match="zero datasets"):
        CS.combine([], dataset="x", src_registry=internal_sources())


def test_combine_refuses_a_single_dataset(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-alpha")
    with pytest.raises(CS.CorpusSetError, match="at least two"):
        CS.combine([a], dataset="x", src_registry=internal_sources())


def test_combined_dataset_records_its_lineage(tmp_path):
    a = _build(tmp_path, 4, "a", "skyla-alpha")
    b = _build(tmp_path, 4, "b", "skyla-beta")
    dv = CS.combine([a, b], dataset="skyla-combined-m6",
                    weights={"alpha": 0.5, "beta": 0.5},
                    src_registry=internal_sources())
    assert a.version in dv.notes and b.version in dv.notes
    assert dv.quality["mix"]["schema"] == "skyla-mix-manifest/1"


# ---------------------------------------------------------------------------
# immutability
# ---------------------------------------------------------------------------

def test_immutability_check_passes_for_frozen_versions(tmp_path):
    a = _build(tmp_path, 4, "a", "skyla-alpha")
    assert CS.verify_frozen([a], root=tmp_path / "datasets")["ok"] is True


def test_immutability_check_detects_changed_content(tmp_path):
    a = _build(tmp_path, 4, "a", "skyla-alpha")
    base = tmp_path / "datasets" / a.dataset / a.version
    path = base / "documents.jsonl"
    lines = path.read_text().splitlines()
    d = json.loads(lines[0])
    d["text"] = d["text"] + "\nextra"
    lines[0] = json.dumps(d, sort_keys=True)
    path.write_text("\n".join(lines) + "\n")
    # Rewrite the checksum file too, so the only thing left that can detect the
    # edit is the fingerprint comparison rather than a checksum mismatch.
    if (base / "checksums.txt").exists():
        (base / "checksums.txt").write_text("")
    report = CS.verify_frozen([a], root=tmp_path / "datasets")
    assert report["ok"] is False, "an edited document must not reload as itself"
    # The edit is caught either as a changed fingerprint or as an unreadable
    # version, depending on whether the checksum file still covers the file.
    # Both are detection; the test asserts detection, not which route.
    assert report["changed"] or report["unreadable"]


def test_immutability_check_detects_a_missing_version(tmp_path):
    a = _build(tmp_path, 3, "a", "skyla-alpha")
    gone = registry.DatasetVersion(dataset="skyla-gone", version="skyla-gone-abc",
                                  fingerprint="f" * 64, records=[], split=None)
    report = CS.verify_frozen([gone], root=tmp_path / "datasets")
    assert report["ok"] is False
    assert report["missing"]
