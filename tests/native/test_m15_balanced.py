"""Guards on the M15 balanced evaluation view.

The view's whole purpose is to stop a large domain from dominating the reported
number. A view that silently stops doing that is worse than no view, because the
resulting number still looks balanced. These tests check the properties that make
it balanced rather than checking that it exists.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.balanced import (  # noqa: E402
    REQUIRED_LANGUAGES, document_language, group_weights, language_coverage,
    weights_fingerprint)

MANIFEST = ROOT / "skyla/native/manifests/m14-split-v1.json"


@pytest.fixture(scope="module")
def corpus():
    docs, fp = D.load_documents()
    manifest = D.SplitManifest.load(MANIFEST)
    return docs, manifest, {d.doc_id: d for d in docs}


@pytest.mark.parametrize("split", ["val", "test"])
def test_weights_sum_to_one(corpus, split):
    _docs, manifest, _by = corpus
    w = group_weights(manifest, split)
    assert abs(sum(w.values()) - 1.0) < 1e-12


@pytest.mark.parametrize("split", ["val", "test"])
def test_every_document_is_weighted(corpus, split):
    _docs, manifest, _by = corpus
    w = group_weights(manifest, split)
    assert set(w) == set(manifest.split_docs(split))


def test_document_weighting_beats_byte_weighting(corpus):
    """Biology must not dominate the test view, though it dominates test bytes.

    This is the defect the view exists to correct, so it is asserted directly: in
    the M14 split, biology is 87.9% of test characters. In the balanced view no
    single group may carry more than a fair share.
    """
    docs, manifest, by = corpus
    w = group_weights(manifest, "test")
    biology_share = sum(v for k, v in w.items()
                        if manifest.documents[k]["source_id"]
                        == "src7-biology-textbook")
    n_groups = len({(manifest.documents[k]["source_id"],
                     document_language(k, manifest.documents[k]))
                    for k in manifest.split_docs("test")})
    assert biology_share == pytest.approx(1.0 / n_groups, abs=1e-9)
    bio_bytes = sum(by[k].n_chars for k in manifest.split_docs("test")
                    if manifest.documents[k]["source_id"]
                    == "src7-biology-textbook")
    total_bytes = sum(by[k].n_chars for k in manifest.split_docs("test"))
    assert bio_bytes / total_bytes > 0.8, "premise: biology dominates test bytes"


@pytest.mark.parametrize("split", ["val", "test"])
def test_groups_are_equally_weighted(corpus, split):
    """Every (source, language) group carries the same total weight."""
    _docs, manifest, _by = corpus
    w = group_weights(manifest, split)
    totals: dict[tuple[str, str], float] = {}
    for doc_id, weight in w.items():
        meta = manifest.documents[doc_id]
        key = (meta["source_id"], document_language(doc_id, meta))
        totals[key] = totals.get(key, 0.0) + weight
    assert len(totals) >= 2
    first = next(iter(totals.values()))
    for key, total in totals.items():
        assert total == pytest.approx(first, rel=1e-9), key


def test_weights_are_deterministic(corpus):
    _docs, manifest, _by = corpus
    a = weights_fingerprint(group_weights(manifest, "test"))
    b = weights_fingerprint(group_weights(manifest, "test"))
    assert a == b
    assert len(a) == 64


def test_absent_required_language_is_reported_not_invented(corpus):
    """Arabic is required by the brief and absent from the corpus.

    The view must say so. Silently omitting it, or inventing coverage, is exactly
    the failure this test exists to prevent.
    """
    docs, manifest, _by = corpus
    cov = language_coverage(docs, manifest)
    assert "arabic" in cov["missing_required"]
    assert cov["required_language_status"]["arabic"] == "ABSENT FROM CORPUS"
    for lang in ("english", "german", "french", "spanish", "italian",
                 "portuguese", "persian", "chinese", "japanese"):
        assert cov["required_language_status"][lang] == "present", lang


def test_language_coverage_covers_every_document(corpus):
    docs, manifest, _by = corpus
    cov = language_coverage(docs, manifest)
    for split in ("train", "val", "test"):
        counted = sum(cov[split]["documents"].values())
        assert counted == len(manifest.split_docs(split))


def test_code_and_book_sources_are_english(corpus):
    """`document_language` asserts English for non-dialogue sources.

    That assertion is only legitimate if true, so it is checked rather than
    assumed: no non-dialogue document may contain a high proportion of
    non-Latin script.
    """
    docs, manifest, by = corpus
    for doc_id in manifest.split_docs("train"):
        meta = manifest.documents[doc_id]
        if meta["source_id"] == "src7-dialogue-corpus":
            continue
        text = by[doc_id].text
        sample = text[:4000]
        non_ascii = sum(1 for c in sample if ord(c) > 127)
        assert non_ascii / max(1, len(sample)) < 0.02, doc_id


def test_dialogue_language_comes_from_the_group_metadata(corpus):
    _docs, manifest, _by = corpus
    seen = set()
    for doc_id in manifest.split_docs("val"):
        meta = manifest.documents[doc_id]
        if meta["source_id"] == "src7-dialogue-corpus":
            lang = document_language(doc_id, meta)
            assert lang and lang != "unknown"
            seen.add(lang)
    assert "japanese" in seen
