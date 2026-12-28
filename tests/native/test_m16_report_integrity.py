"""M16: the reporting-integrity validator must catch deliberately introduced errors.

The brief requires that a substituted checkpoint label, sample attribution or
reported statistic make validation FAIL. These tests construct each failure mode
explicitly rather than trusting that the validator is strict enough.
"""
from __future__ import annotations

import json

import pytest

from skyla.native.report_check import (Claim, check_sample_attribution,
                                       check_statistic, extract_quoted_rows,
                                       registry_counts)


@pytest.fixture
def artifacts(tmp_path):
    """Two fake checkpoints whose outputs differ, as M15's ref/large did."""
    ref = tmp_path / "ref-s1-5000k_ckpt-5000000.json"
    large = tmp_path / "large-s1-5000k_ckpt-5000000.json"
    ref.write_text(json.dumps({"samples": [
        {"prompt_id": "bio-en-01", "decoder": "greedy",
         "text": "ical to the cowestance and ht cowort coco"},
        {"prompt_id": "fa-01", "decoder": "norepeat",
         "text": " خیندمن چیه قبارم\nA: شمان توع؟"},
    ]}), encoding="utf-8")
    large.write_text(json.dumps({"samples": [
        {"prompt_id": "bio-en-01", "decoder": "greedy",
         "text": "ical resure comples and resure comples"},
        {"prompt_id": "fa-01", "decoder": "norepeat",
         "text": " خشمندم\nA: بارمان و؟"},
    ]}), encoding="utf-8")
    return {"ref": ref, "large": large}


def test_correct_attribution_passes(artifacts):
    claims = [Claim(text="ical to the cowestance and ht cowort coco",
                    source_file=str(artifacts["ref"]),
                    prompt_id="bio-en-01", decoder="greedy")]
    assert check_sample_attribution(claims) == []


def test_wrong_text_is_caught(artifacts):
    """The M15 error: quoting the 5M checkpoint under a 614K heading."""
    claims = [Claim(text="this text is in no artifact",
                    source_file=str(artifacts["ref"]),
                    prompt_id="bio-en-01", decoder="greedy")]
    failures = check_sample_attribution(claims)
    assert failures
    assert failures[0].kind == "ATTRIBUTION_MISMATCH"


def test_sample_belonging_to_another_checkpoint_is_caught(artifacts):
    """Quoting large's output but attributing it to ref must fail."""
    claims = [Claim(text="ical resure comples and resure comples",
                    source_file=str(artifacts["ref"]),
                    prompt_id="bio-en-01", decoder="greedy")]
    failures = check_sample_attribution(claims)
    assert failures
    assert failures[0].kind in ("ATTRIBUTION_MISMATCH", "WRONG_CHECKPOINT")


def test_missing_prompt_is_caught(artifacts):
    claims = [Claim(text="anything", source_file=str(artifacts["ref"]),
                    prompt_id="nope", decoder="greedy")]
    assert check_sample_attribution(claims)[0].kind == "MISSING_SAMPLE"


def test_missing_artifact_is_caught(tmp_path):
    claims = [Claim(text="x", source_file=str(tmp_path / "absent.json"),
                    prompt_id="a", decoder="b")]
    assert check_sample_attribution(claims)[0].kind == "MISSING_ARTIFACT"


def test_statistic_mismatch_is_caught():
    assert check_statistic("ref mean", 4.5542, 4.5542) == []
    failures = check_statistic("ref mean", 4.5542, 4.3656)
    assert failures and failures[0].kind == "STATISTIC_MISMATCH"


def test_statistic_tolerance_is_respected():
    assert check_statistic("x", 1.0000, 1.00001, tolerance=1e-4) == []
    assert check_statistic("x", 1.0, 1.01, tolerance=1e-4)


def test_quoted_row_extraction():
    report = """
| prompt | decoder | output |
|---|---|---|
| The cell membrane | greedy | `abc def` |
"""
    rows = extract_quoted_rows(report)
    assert rows == [("The cell membrane", "greedy", "abc def")]


def test_registry_counts_are_derived_from_records(tmp_path):
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"records": {
        "a": {"status": "EVALUATED"},
        "b": {"status": "EVALUATED"},
        "c": {"status": "REJECTED"},
    }}), encoding="utf-8")
    assert registry_counts(reg) == {"EVALUATED": 2, "REJECTED": 1}


def test_registry_counts_do_not_assume_approved(tmp_path):
    """A registry with no APPROVED record must report none."""
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"records": {"a": {"status": "EVALUATED"}}}),
                   encoding="utf-8")
    assert "APPROVED" not in registry_counts(reg)


# ---------------------------------------------------------------- checkpoint I/O
def test_save_weights_refuses_path_that_would_overwrite_the_blob(tmp_path):
    """Regression: passing '<dir>/final.f64' made save_weights write the JSON
    header over the binary, producing a 784-byte 'checkpoint' that still
    reported a valid hash. Twelve M16 runs were lost to this."""
    from skyla.native.kernel import NativeKernel
    from skyla.native.train_kernel import save_weights
    k = NativeKernel(512, 64, 3, 128)
    with pytest.raises(ValueError, match=r"must not end in \.f64"):
        save_weights(tmp_path / "final.f64", k)


def test_save_weights_round_trips_at_full_size(tmp_path):
    from skyla.native.kernel import NativeKernel
    from skyla.native.train_kernel import load_weights, save_weights
    k = NativeKernel(512, 64, 3, 128)
    header = save_weights(tmp_path / "final.json", k)
    blob = tmp_path / "final.f64"
    assert blob.stat().st_size == k.n_params * 8
    back = load_weights(tmp_path / "final.json")
    assert back.weights_sha256() == header["weights_sha256"]
