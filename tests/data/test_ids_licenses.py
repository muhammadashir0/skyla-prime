"""Stable identity and licence eligibility.

Licence decisions are the ones most likely to be quietly wrong: an ineligible
licence that resolves to "fine" is a legal problem, and the failure is silent.
Every branch of the decision table is asserted here.
"""
from __future__ import annotations

import pytest

from skyla.data import ids, licenses


# ---------------------------------------------------------------------------
# identity
# ---------------------------------------------------------------------------

def test_sha256_text_is_utf8_bytes():
    assert ids.sha256_text("é") == ids.sha256_bytes("é".encode("utf-8"))


def test_normalise_text_is_crlf_insensitive():
    assert ids.normalise_text("a\r\nb") == ids.normalise_text("a\nb")


def test_document_id_stable_across_newline_convention():
    assert ids.document_id("line1\r\nline2\r\n") == ids.document_id("line1\nline2\n")


def test_document_id_depends_on_content():
    assert ids.document_id("x") != ids.document_id("y")


def test_document_id_ignores_short_ids_for_paths():
    """Path is not part of the content identity; provenance carries it instead."""
    assert len(ids.document_id("x")) == 64


def test_canonical_json_is_key_order_independent():
    assert ids.sha256_json({"a": 1, "b": 2}) == ids.sha256_json({"b": 2, "a": 1})


def test_canonical_json_distinguishes_types():
    assert ids.sha256_json({"a": 1}) != ids.sha256_json({"a": "1"})


def test_short_id_is_prefix_of_fingerprint():
    fp = ids.sha256_text("x")
    assert fp.startswith(ids.short_id(fp))


def test_never_uses_builtin_hash():
    """`hash()` is salted per process; an id derived from it is not an id."""
    import ast, inspect
    tree = ast.parse(inspect.getsource(ids))
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "hash"]
    assert not calls, "ids.py calls hash(); use sha256_bytes/blake2b instead"


def test_ids_are_identical_across_processes():
    """The property `hash()` cannot provide: same input, different process."""
    import subprocess, sys
    code = ("import sys; sys.path.insert(0,'.');"
            "from skyla.data import ids;"
            "print(ids.document_id('cross-process'))")
    outs = {subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, cwd=".").stdout.strip()
            for _ in range(2)}
    assert outs == {ids.document_id("cross-process")}


# ---------------------------------------------------------------------------
# licences
# ---------------------------------------------------------------------------

def test_registry_id_is_stable():
    """The id moves only when the registry's contents change.

    Milestone 6 recorded `lic-7bc2c7f46e6d`. Milestone 7 registered BSD-3-Clause
    for the acquired dialogue corpus, which is a content change, so the id moved
    to `lic-1d6df98be61b`. Existing datasets keep the id they were built with,
    recorded in their own manifests.
    """
    """Pinned: a registry edit must change this, and it must change visibly."""
    assert licenses.registry_id() == "lic-1d6df98be61b"


def test_registry_id_changes_when_a_licence_is_added():
    """The id is a content hash, so adding a licence cannot be invisible."""
    before = licenses.registry_id()
    extra = licenses.Licence(
        id="TEST-ONLY-1.0", name="test", rights=licenses.get("MIT").rights,
        url="", confidence=1.0, notes="test")
    licenses.LICENCES["TEST-ONLY-1.0"] = extra
    try:
        assert licenses.registry_id() != before
    finally:
        del licenses.LICENCES["TEST-ONLY-1.0"]


def test_registry_fingerprint_is_stable():
    assert licenses.fingerprint() == licenses.fingerprint()
    assert len(licenses.fingerprint()) == 64


@pytest.mark.parametrize("licence_id", [
    "MIT", "Apache-2.0", "CC0-1.0", "PD-US", "CC-BY-4.0",
    "SKYLA-ORIGINAL", "SKYLA-SYNTHETIC", "PSF-2.0",
])
def test_unambiguously_trainable_licences(licence_id):
    r = licenses.check(licence_id, purpose="commercial")
    assert r.eligible
    assert not r.requires_review


@pytest.mark.parametrize("licence_id", ["CC-BY-SA-4.0", "ODbL-1.0"])
def test_share_alike_is_research_only_and_flagged(licence_id):
    """Share-alike, not permissive: research training only, and a human looks."""
    research = licenses.check(licence_id, purpose="research")
    assert research.eligible
    assert research.requires_review
    assert not licenses.check(licence_id, purpose="commercial").eligible


def test_non_commercial_is_research_only():
    assert licenses.check("CC-BY-NC-4.0", purpose="research").eligible
    assert not licenses.check("CC-BY-NC-4.0", purpose="commercial").eligible


def test_unknown_licence_is_refused():
    r = licenses.check("UNKNOWN")
    assert not r.eligible
    assert r.reasons


def test_unregistered_licence_is_refused_not_guessed():
    """A typo'd or new licence id must not resolve to a permissive default."""
    for bad in ("GPL-3.0", "mit", "MIT-ish", "", "Proprietary", "PSF"):
        r = licenses.check(bad)
        assert not r.eligible, f"{bad!r} should not be eligible"


def test_confidence_below_threshold_is_refused():
    """PD-US carries 0.90 confidence; demanding 0.95 refuses it."""
    assert licenses.get("PD-US").confidence < 0.95
    assert not licenses.check("PD-US", min_confidence=0.95).eligible
    assert licenses.check("PD-US", min_confidence=0.85).eligible


def test_rights_flags_are_independent():
    """Redistribution is not implied by training permission."""
    mit = licenses.get("MIT")
    assert mit.rights.training_use and mit.rights.redistribution
    assert mit.rights.modification and mit.rights.commercial_use
    nc = licenses.get("CC-BY-NC-4.0")
    assert nc.rights.training_use and not nc.rights.commercial_use
    # A licence that permits modification but not commercial use is a real
    # combination; collapsing the flags would lose it.
    assert nc.rights.modification and not nc.rights.commercial_use


def test_every_registered_licence_is_documented():
    for lic in licenses.LICENCES.values():
        assert lic.rights is not None
        assert lic.notes, f"{lic.id} has no notes explaining its rights"
    # UNKNOWN is the one entry with zero confidence: it must always be refused.
    assert licenses.get("UNKNOWN").confidence == 0.0
    assert all(l.confidence > 0 for k, l in licenses.LICENCES.items()
               if k != "UNKNOWN")
