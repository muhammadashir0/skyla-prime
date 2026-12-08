"""Tests for the canonical evaluation manifest.

The manifest exists because four different bits/byte figures for one checkpoint
were in circulation. Its job is to make "am I comparing the same thing?"
answerable mechanically rather than by argument.
"""

from __future__ import annotations

import json
import math

import pytest

from skyla.evaluation.canonical import (
    FORMULA_TEXT,
    CanonicalManifest,
    bits_per_byte,
    bits_per_token,
    compare_manifests,
    text_sha256,
)


# ---------------------------------------------------------------------------
# the formula, in isolation
# ---------------------------------------------------------------------------

def test_bits_per_byte_matches_the_corrected_figures():
    """Pins the arithmetic the whole milestone rests on."""
    assert bits_per_byte(527367.4416417959, 198425) == pytest.approx(3.8343,
                                                                   abs=1e-4)
    assert bits_per_byte(264522.95138046925, 100067) == pytest.approx(3.8137,
                                                                     abs=1e-4)


def test_the_original_defect_is_reproduced_by_the_wrong_denominator():
    """0.6422 came from dividing by a token count where bytes belong.

    990,264 is the token-position count misread as a byte count; 198,426 is the
    real byte count of the same region. The ratio of the two results is the
    inflation factor.
    """
    nll = 440708.0
    wrong = nll / (990264 * math.log(2))     # tokens used as bytes
    right = nll / (198426 * math.log(2))     # bytes
    assert wrong == pytest.approx(0.6421, abs=1e-3)
    assert right == pytest.approx(3.2043, abs=1e-3)
    assert right / wrong == pytest.approx(990264 / 198426, rel=1e-9)


def test_zero_bytes_is_refused_not_divided_by():
    with pytest.raises(ValueError, match="denominator"):
        bits_per_byte(100.0, 0)


def test_negative_nll_is_refused():
    with pytest.raises(ValueError):
        bits_per_byte(-1.0, 100)


def test_bits_per_token_is_refused_on_zero_tokens():
    with pytest.raises(ValueError):
        bits_per_token(10.0, 0)


def test_formula_text_states_every_position_is_counted_once():
    assert "once" in FORMULA_TEXT
    assert "overlapping" in FORMULA_TEXT.lower()


# ---------------------------------------------------------------------------
# manifest identity
# ---------------------------------------------------------------------------

def _manifest(**overrides) -> CanonicalManifest:
    base = dict(
        checkpoint_file_sha256="a" * 64, checkpoint_fingerprint="f" * 64,
        checkpoint_steps=500, n_params=112560,
        model_config={"n_layer": 3, "n_embd": 48},
        tokenizer_sha256="b" * 64, vocab_size=512,
        corpus_version="v2-abc", corpus_fingerprint="c" * 64,
        corpus_text_sha256="d" * 64, n_docs=129,
        split_train_sha256="e" * 64, split_val_sha256="1" * 64,
        split_test_sha256="2" * 64,
        n_train_tokens=1000, n_val_tokens=100, n_test_tokens=100,
        scoring_commit="deadbeef", scoring_module_sha256="3" * 64,
        formula=FORMULA_TEXT, region_name="val_tail_10pct",
        region_start_token=900, region_end_token=1000,
        n_scored_tokens=99, n_scored_bytes=198, source_bytes=199,
        block_size=64, seed=1337, eval_params={"max_windows": None},
        total_nll_nats=500.0, bits_per_byte=3.6, bits_per_token=7.2,
        cross_entropy=5.05, perplexity=156.0,
    )
    base.update(overrides)
    return CanonicalManifest(**base)


def test_identity_excludes_results():
    """Two manifests that differ only in results must have equal identity.

    If a result were part of the identity, an evaluation could never be shown
    to be a re-run of another.
    """
    a = _manifest(bits_per_byte=3.6, total_nll_nats=500.0)
    b = _manifest(bits_per_byte=9.9, total_nll_nats=1.0)
    assert a.identity() == b.identity()
    assert a.identity_sha256() == b.identity_sha256()


@pytest.mark.parametrize("field,value", [
    ("checkpoint_file_sha256", "z" * 64),
    ("checkpoint_fingerprint", "y" * 64),
    ("tokenizer_sha256", "x" * 64),
    ("corpus_fingerprint", "w" * 64),
    ("corpus_text_sha256", "v" * 64),
    ("scoring_module_sha256", "u" * 64),
    ("split_val_sha256", "t" * 64),
    ("region_start_token", 901),
    ("block_size", 128),
    ("seed", 7),
    ("n_scored_bytes", 197),
])
def test_identity_changes_with_every_input(field, value):
    """Every field that can change a number must change the identity."""
    a = _manifest()
    b = _manifest(**{field: value})
    assert a.identity_sha256() != b.identity_sha256()


# ---------------------------------------------------------------------------
# comparison
# ---------------------------------------------------------------------------

def test_identical_manifests_compare_identical():
    r = compare_manifests(_manifest(), _manifest())
    assert r["comparable"] is True
    assert r["same_result"] is True
    assert "IDENTICAL" in r["verdict"]


def test_same_inputs_different_result_is_called_impossible():
    """If the inputs are the same, a differing number is a failure, not a finding."""
    r = compare_manifests(_manifest(bits_per_byte=3.6),
                          _manifest(bits_per_byte=4.1))
    assert r["comparable"] is True
    assert r["same_result"] is False
    assert "IMPOSSIBLE" in r["verdict"]


def test_different_inputs_are_named_not_just_flagged():
    r = compare_manifests(_manifest(), _manifest(region_name="test_tail_5pct",
                                                 region_start_token=950))
    assert r["comparable"] is False
    assert "region_name" in r["differing_fields"]
    assert "region_start_token" in r["differing_fields"]
    assert "not comparable" in r["verdict"]


def test_comparison_reports_the_delta():
    r = compare_manifests(_manifest(bits_per_byte=3.6),
                          _manifest(bits_per_byte=3.9))
    assert r["delta_bits_per_byte"] == pytest.approx(0.3)


# ---------------------------------------------------------------------------
# hashing
# ---------------------------------------------------------------------------

def test_text_hash_is_stable_and_sensitive():
    assert text_sha256("hello") == text_sha256("hello")
    assert text_sha256("hello") != text_sha256("hellp")


def test_text_hash_counts_bytes_not_characters():
    """Multibyte text must hash on its UTF-8 bytes, matching the metric."""
    import hashlib
    assert text_sha256("é") == hashlib.sha256("é".encode()).hexdigest()


# ---------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------

def test_manifest_round_trips_with_its_identity(tmp_path):
    m = _manifest()
    p = m.write(tmp_path / "m.json")
    data = json.loads(p.read_text())
    assert data["identity_sha256"] == m.identity_sha256()
    assert data["schema"] == "skyla-canonical-eval/1"
    assert data["formula"] == FORMULA_TEXT


# ---------------------------------------------------------------------------
# regression: provenance must not masquerade as incomparability
# ---------------------------------------------------------------------------

def test_a_commit_change_alone_does_not_break_comparability():
    """Regression: the first reproducibility check failed on a docs commit.

    Two runs of the canonical evaluation produced NLL values identical to the
    last digit, but their identities differed because a report had been
    committed between them. The commit records provenance; the scoring module
    hash is what guards the arithmetic.
    """
    a = _manifest(scoring_commit="aaaa1111", bits_per_byte=3.8201)
    b = _manifest(scoring_commit="bbbb2222", bits_per_byte=3.8201)
    assert a.identity_sha256() == b.identity_sha256()
    r = compare_manifests(a, b)
    assert r["comparable"] is True
    assert r["same_result"] is True


def test_a_scoring_module_change_does_break_comparability():
    """The field that actually guards the arithmetic must still bite."""
    a = _manifest(scoring_module_sha256="a" * 64)
    b = _manifest(scoring_module_sha256="b" * 64)
    assert a.identity_sha256() != b.identity_sha256()
    r = compare_manifests(a, b)
    assert r["comparable"] is False
    assert "scoring_module_sha256" in r["differing_fields"]


def test_provenance_is_recorded_even_though_it_is_not_compared():
    m = _manifest(scoring_commit="deadbeef")
    p = m.provenance()
    assert p["scoring_commit"] == "deadbeef"
    assert "scoring_module_sha256" in p
    assert "scoring_commit" not in m.identity()


def test_written_manifest_carries_provenance(tmp_path):
    m = _manifest()
    data = json.loads(m.write(tmp_path / "m.json").read_text())
    assert data["provenance"]["scoring_commit"] == m.scoring_commit
    assert data["identity_sha256"] == m.identity_sha256()
