"""M14.1 — split composition and tokenizer-utilisation guards.

Why these exist: M14 reported that the test split was "effectively a biology
textbook split". That is true by characters (87.9%) and false by documents (only
10 of 53 are biology). The character-weighted view hid the fact that 43 of 53 test
documents are dialogue-corpus files, mostly multilingual.

These tests pin the composition so a future change cannot silently alter it, and
so the claim in the documentation is checked rather than asserted.
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

import pytest

MANIFEST = Path("skyla/native/manifests/m14-split-v1.json")


@pytest.fixture(scope="module")
def manifest():
    from skyla.native.data import SplitManifest
    if not MANIFEST.exists():
        pytest.skip("split manifest not present")
    return SplitManifest.load(MANIFEST)


@pytest.fixture(scope="module")
def doc_chars(manifest):
    """Character counts per document, from the committed manifest."""
    return {d: m["n_chars"] for d, m in manifest.documents.items()}


def test_test_split_is_mostly_dialogue_by_document_count(manifest):
    """The documented composition: 10 biology documents, 43 dialogue documents."""
    counts = collections.Counter()
    for doc_id in manifest.split_docs("test"):
        counts[manifest.documents[doc_id]["source_id"]] += 1
    assert counts["src7-biology-textbook"] == 10
    assert counts["src7-dialogue-corpus"] == 43
    assert counts["src7-algorithms-python"] == 0
    assert counts["src7-euclid-heath"] == 0
    assert sum(counts.values()) == 53


def test_test_split_is_mostly_biology_by_character_count(manifest, doc_chars):
    """Both views are true at once; the report must state which it is using."""
    by_source = collections.Counter()
    total = 0
    for doc_id in manifest.split_docs("test"):
        by_source[manifest.documents[doc_id]["source_id"]] += doc_chars[doc_id]
        total += doc_chars[doc_id]
    assert total == 563_034
    assert by_source["src7-biology-textbook"] / total > 0.85


def test_test_contains_no_code_and_no_euclid(manifest):
    """Declared limitation of M14 that must not be quietly changed."""
    sources = {manifest.documents[d]["source_id"]
               for d in manifest.split_docs("test")}
    assert "src7-algorithms-python" not in sources
    assert "src7-euclid-heath" not in sources


def test_group_atomicity_holds_for_every_group(manifest):
    by_group = collections.defaultdict(set)
    for doc_id, meta in manifest.documents.items():
        by_group[meta["group"]].add(meta["split"])
    split_groups = [g for g, s in by_group.items() if len(s) > 1]
    assert not split_groups, f"groups split across splits: {split_groups[:3]}"


def test_split_counts_are_stable(manifest):
    """Pinned so a regeneration that changes the assignment is visible."""
    assert len(manifest.split_docs("train")) == 319
    assert len(manifest.split_docs("val")) == 79
    assert len(manifest.split_docs("test")) == 53


def test_manifest_fingerprint_is_pinned(manifest):
    assert manifest.fingerprint() == (
        "b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1")


def test_every_document_has_a_group(manifest):
    missing = [d for d, m in manifest.documents.items() if not m.get("group")]
    assert not missing, f"{len(missing)} documents have no group"


# ----------------------------------------------------------- tokenizer use
def test_tokenizer_vocabulary_is_not_collapsed():
    """Guards against a regression of the encoder bug that produced 1.00 B/token.

    All 253 merges must be reachable. M14 measured 52.5% of training tokens as
    merged pieces; a tokenizer that stopped merging would drop this sharply.
    """
    from skyla.native import data as D
    from skyla.native.tokenizer import MERGE_BASE, NativeTokenizer

    tok = NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")
    text = ("the quick brown fox jumps over the lazy dog. " * 400)
    ids = tok.encode(text)
    merged = sum(1 for i in ids if i >= MERGE_BASE)
    assert merged / len(ids) > 0.4, (
        f"only {merged / len(ids):.1%} of tokens are merged pieces; "
        f"the encoder may have regressed to near-raw-byte behaviour")


def test_all_learned_merges_are_reachable():
    """Every learned merge must appear somewhere in the encoding of real text.

    Dead vocabulary would mean the tokenizer and the encoder disagree about the
    merge table. Note the definition of "reachable": a merge can appear as a
    standalone token *or* as a child inside a longer merged token, because merges
    nest. Only a merge that is neither is genuinely dead.
    """
    from skyla.native import data as D
    from skyla.native.tokenizer import MERGE_BASE, NativeTokenizer

    tok = NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")
    manifest = D.SplitManifest.load(MANIFEST)
    docs, _fp = D.load_documents(manifest.corpus_fingerprint)
    by = {d.doc_id: d for d in docs}
    text = "\n".join(by[i].text for i in manifest.split_docs("train"))
    ids = tok.encode(text)

    def children(tid, out):
        if tid < MERGE_BASE:
            return
        out.add(tid)
        a, b = tok.merges[tid - MERGE_BASE]
        children(a, out)
        children(b, out)

    reachable: set[int] = set()
    for tid in ids:
        children(tid, reachable)

    dead = [i for i in range(len(tok.merges))
            if (MERGE_BASE + i) not in reachable]
    assert not dead, (
        f"{len(dead)} of {len(tok.merges)} merges appear nowhere in the training "
        f"text, directly or as a child of a longer merge: {dead[:10]}")
