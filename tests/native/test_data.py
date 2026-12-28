"""Data pipeline: split integrity, leakage detection, manifest immutability.

These tests use synthetic documents so they run without loading the 4.5 MB corpus,
and so each test can construct the exact hazard it is checking for -- a duplicate
across splits, a manifest that was edited, an empty split.
"""
from __future__ import annotations

import json

import pytest

from skyla.native.data import (DataError, Document, SplitManifest,
                               assert_no_cross_split_leakage, atomic_units,
                               build_manifest, document_group, exact_duplicates,
                               near_duplicates, verify_manifest)

def make_body(tag: str, words: int = 120) -> str:
    """Distinct text per document.

    Each document gets its own vocabulary so that two documents are *not* near-
    duplicates of each other by default. Tests that need a duplicate construct it
    explicitly, which keeps the fixture from accidentally defeating the very
    check under test.
    """
    return " ".join(f"{tag}w{i}" for i in range(words))


def make_docs(n_per_source=10, sources=("s1", "s2"), groups=10):
    docs = []
    for src in sources:
        for i in range(n_per_source):
            g = i % groups
            docs.append(Document(
                doc_id=f"{src}#dir{g}/{src}_doc{i}.md",
                source_id=src,
                text=make_body(f"{src}{i}"),
                licence_id="MIT",
                text_sha256="0" * 64,
            ))
    return docs


# ------------------------------------------------------------------ grouping
def test_document_group_uses_directory_structure():
    assert document_group("src7-biology-textbook#docs/manuscript/unit_IV/x.md",
                          "src7-biology-textbook") == "src7-biology-textbook/unit_IV"
    assert document_group("src7-dialogue-corpus#chatterbot_corpus/data/english/a.yml",
                          "src7-dialogue-corpus") == "src7-dialogue-corpus/english"
    assert document_group("src7-euclid-heath#heath/III/33.md",
                          "src7-euclid-heath") == "src7-euclid-heath/III"
    assert document_group("src7-algorithms-python#maths/abs.py",
                          "src7-algorithms-python") == "src7-algorithms-python/maths"


def test_group_is_atomic():
    """Two documents in the same group must land in the same split."""
    docs = make_docs()
    m = build_manifest(docs, "fp", fractions={"train": 0.6, "val": 0.2,
                                              "test": 0.2})
    by_group = {}
    for doc_id, meta in m.documents.items():
        by_group.setdefault(meta["group"], set()).add(meta["split"])
    for group, splits in by_group.items():
        assert len(splits) == 1, f"group {group} was split across {splits}"


# ------------------------------------------------------------- exact dupes
def test_exact_duplicate_detection():
    docs = make_docs(3)
    docs[1].text = docs[0].text
    dups = exact_duplicates(docs)
    assert len(dups) == 1
    assert len(next(iter(dups.values()))) == 2


def test_no_duplicates_in_synthetic_corpus():
    assert exact_duplicates(make_docs()) == {}


# -------------------------------------------------------------- near dupes
CONTENT_A = make_body("alpha")
CONTENT_C = make_body("gamma")
# A genuinely similar but not identical document: one token in 120 changed.
# Replacing a *substring* would alter every token ("alpha" is in "alphaw"):
# measured, that still gives 0.97 Jaccard. Editing one token is the tight case.
CONTENT_A_NEAR = CONTENT_A.replace("alphaw1 ", "omegaw1 ")


def test_near_duplicate_detection():
    docs = [
        Document("a", "s", CONTENT_A, "MIT", "0" * 64),
        Document("b", "s", CONTENT_A_NEAR, "MIT", "1" * 64),
        Document("c", "s", CONTENT_C, "MIT", "2" * 64),
    ]
    pairs = near_duplicates(docs, threshold=0.5)
    assert pairs, "near-identical documents were not detected"
    found = {frozenset((a, b)) for _j, a, b in pairs}
    assert frozenset(("a", "b")) in found
    assert frozenset(("a", "c")) not in found


def test_identical_text_is_maximum_similarity():
    docs = [Document("a", "s", CONTENT_A, "MIT", "0" * 64),
            Document("b", "s", CONTENT_A, "MIT", "1" * 64)]
    pairs = near_duplicates(docs, threshold=0.1)
    assert pairs[0][0] == pytest.approx(1.0)


def test_cross_split_near_duplicate_is_rejected():
    docs = [
        Document("a", "s", CONTENT_A, "MIT", "0" * 64, split="train"),
        Document("b", "s", CONTENT_A, "MIT", "1" * 64, split="test"),
    ]
    pairs = near_duplicates(docs, 0.5)
    with pytest.raises(DataError, match="near-duplicate across splits"):
        assert_no_cross_split_leakage(docs, pairs)


def test_within_split_near_duplicate_is_allowed():
    docs = [
        Document("a", "s", CONTENT_A, "MIT", "0" * 64, split="train"),
        Document("b", "s", CONTENT_A, "MIT", "1" * 64, split="train"),
    ]
    assert_no_cross_split_leakage(docs, near_duplicates(docs, 0.5))


def test_near_duplicates_are_unioned_into_one_unit():
    """Similar documents must be atomic even across different groups."""
    docs = [
        Document("s#g1/x", "s", CONTENT_A, "MIT", "0" * 64),
        Document("s#g2/y", "s", CONTENT_A, "MIT", "1" * 64),
        Document("s#g3/z", "s", CONTENT_C, "MIT", "2" * 64),
    ]
    units, _pairs = atomic_units(docs, cluster_threshold=0.5)
    unit_of = {d: u for u, members in units.items() for d in members}
    assert unit_of["s#g1/x"] == unit_of["s#g2/y"]
    assert unit_of["s#g3/z"] != unit_of["s#g1/x"]


# ------------------------------------------------------------------ splits
def test_all_documents_assigned_exactly_once():
    docs = make_docs(10)
    m = build_manifest(docs, "fp")
    assert len(m.documents) == len(docs)
    assert all(meta["split"] in ("train", "val", "test")
               for meta in m.documents.values())


def test_split_proportions_are_roughly_respected():
    docs = make_docs(30)      # 30 groups per source: enough granularity
    m = build_manifest(docs, "fp", fractions={"train": 0.8, "val": 0.1,
                                              "test": 0.1})
    total = sum(meta["n_chars"] for meta in m.documents.values())
    share = {s: sum(meta["n_chars"] for meta in m.documents.values()
                    if meta["split"] == s) / total
             for s in ("train", "val", "test")}
    assert share["train"] > 0.6
    assert share["test"] > 0.0


def test_empty_split_is_rejected():
    """If units are too coarse to populate a split, that is an error, not a
    silently unbalanced dataset."""
    docs = [Document(f"s#g/{i}", "s", make_body(str(i)), "MIT", "0" * 64)
            for i in range(4)]      # all one group -> all one unit
    with pytest.raises(DataError, match="came out empty"):
        build_manifest(docs, "fp")


def test_build_is_deterministic():
    a = build_manifest(make_docs(), "fp")
    b = build_manifest(make_docs(), "fp")
    assert a.fingerprint() == b.fingerprint()


# --------------------------------------------------------------- manifest
def test_manifest_roundtrip(tmp_path):
    m = build_manifest(make_docs(), "fp")
    path = tmp_path / "m.json"
    m.save(path)
    loaded = SplitManifest.load(path)
    assert loaded.fingerprint() == m.fingerprint()
    assert loaded.documents == m.documents


def test_manifest_tampering_is_detected(tmp_path):
    m = build_manifest(make_docs(), "fp")
    path = tmp_path / "m.json"
    m.save(path)
    raw = json.loads(path.read_text())
    first = sorted(raw["documents"])[0]
    raw["documents"][first]["split"] = (
        "test" if raw["documents"][first]["split"] != "test" else "train")
    path.write_text(json.dumps(raw))
    with pytest.raises(DataError, match="fingerprint mismatch"):
        SplitManifest.load(path)


def test_manifest_rejects_unknown_schema(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"schema": "other"}))
    with pytest.raises(DataError, match="schema"):
        SplitManifest.load(path)


def test_fingerprint_covers_only_assignment(tmp_path):
    """Numeric fields must not change the fingerprint, so a cosmetic manifest
    edit does not invalidate results, but a split change does."""
    m = build_manifest(make_docs(), "fp")
    fp1 = m.fingerprint()
    first = sorted(m.documents)[0]
    m.documents[first]["n_chars"] += 1
    assert m.fingerprint() == fp1
    m.documents[first]["split"] = "test"
    assert m.fingerprint() != fp1


def test_verify_manifest_detects_missing_document():
    docs = make_docs()
    m = build_manifest(docs, "fp")
    with pytest.raises(DataError, match="manifest/corpus mismatch"):
        verify_manifest(m, docs[:-1])


def test_verify_manifest_passes_on_match():
    docs = make_docs()
    m = build_manifest(docs, "fp")
    verify_manifest(m, docs)


# ------------------------------------------------------------- corpus-facing
def test_real_manifest_is_loadable_and_balanced():
    """Guards the committed manifest: if it is edited or the corpus moves, this
    fails rather than letting a later run train on an unknown split."""
    from pathlib import Path
    path = Path("skyla/native/manifests/m14-split-v1.json")
    if not path.exists():
        pytest.skip("manifest not built in this checkout")
    m = SplitManifest.load(path)
    assert m.corpus_fingerprint.startswith("1bedd64ab9ed0a7f")
    counts = {s: len(m.split_docs(s)) for s in ("train", "val", "test")}
    assert all(counts[s] > 0 for s in counts), counts
    assert counts["train"] > counts["val"]
    # Group atomicity must hold on the real assignment too.
    by_group = {}
    for doc_id, meta in m.documents.items():
        by_group.setdefault(meta["group"], set()).add(meta["split"])
    assert all(len(v) == 1 for v in by_group.values())
