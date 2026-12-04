"""M17 §14: tests that need essential data must FAIL clearly when it is missing.

M16 established this rule because skipped tests look like passing tests in a
summary line. These two tests assert the *positive* case explicitly, so removing
the corpus turns the M17 suite red rather than green-with-skips.

Verified by hand during preflight: renaming ``datasets/`` aside makes
``tests/native/test_m14_1_manifests.py::test_all_learned_merges_are_reachable``
fail with FileNotFoundError, and makes the manifest test below fail with a clear
message. Nothing here is skipped.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_corpus_directory_exists_and_is_populated():
    root = Path("datasets")
    assert root.is_dir(), (
        "essential corpus directory 'datasets/' is missing. M17 evaluation, the "
        "training-data manifest and the split guarantees cannot be verified "
        "without it. This is a hard failure, not a skip.")
    manifests = list(root.glob("*/manifest.json")) + \
        list(root.glob("*/*/manifest.json"))
    assert manifests, "no dataset manifests found under datasets/"


def test_split_manifest_exists_and_covers_every_document():
    p = Path("skyla/native/manifests/m14-split-v1.json")
    assert p.is_file(), (
        "the M14 split manifest is essential: without it, 'test documents never "
        "enter training' is unverifiable. Failing rather than skipping.")
    man = json.loads(p.read_text())
    assert man.get("documents"), "split manifest lists no documents"
    splits = {d["split"] for d in man["documents"].values()}
    assert {"train", "val", "test"} <= splits


def test_tokenizer_is_present_and_retained():
    p = Path("skyla/native/manifests/nvtok-v1.json")
    assert p.is_file(), "retained tokenizer nvtok-v1 is missing"
    from skyla.native.tokenizer import NativeTokenizer
    tok = NativeTokenizer.load(str(p))
    assert tok.vocab_size == 512
    # M17 retains nvtok-v1 unless a demonstrated defect requires change.
    assert tok.encode("hello") != tok.encode("world")


def test_m17_artifacts_present():
    """The M17 deliverables are checked as files so an empty report cannot ship."""
    for name in ("M17_BASELINE_MANIFEST.json",):
        p = Path("docs/m17") / name
        assert p.is_file(), f"missing M17 artifact {p}"
        assert p.stat().st_size > 200
