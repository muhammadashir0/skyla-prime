"""Quarantine as an admission rule, not a label.

Milestone 5 recorded 34 REVIEW findings and called them quarantined. A check of
the shipped dataset showed 13 of them sitting in the `train` partition, so
"quarantined" was a word rather than a mechanism. These tests are the mechanism.
"""
from __future__ import annotations

import pytest

from skyla.data import review as R
from skyla.data import secrets


HASH = "a" * 64
FIXTURE = "# config\npassword = notarealpassword9\n"


def _review(doc_id="d1", sha=HASH, disposition=R.Disposition.ACCEPTED,
            reviewer="A. Reviewer", rationale="placeholder value in an example"):
    return R.ReviewRecord(doc_id=doc_id, text_sha256=sha,
                          disposition=disposition, reviewer=reviewer,
                          rationale=rationale)


def _scan(text=FIXTURE, path="f.py"):
    return secrets.scan(text, path=path)


# ---------------------------------------------------------------------------
# review records
# ---------------------------------------------------------------------------

def test_anonymous_review_is_refused():
    rec = _review(reviewer="")
    assert any("reviewer" in p for p in rec.problems())
    with pytest.raises(R.ReviewError):
        R.ReviewRegistry().record(rec)


def test_short_rationale_is_refused():
    rec = _review(rationale="fine")
    assert any("rationale" in p for p in rec.problems())


def test_review_must_bind_to_a_content_hash():
    rec = _review(sha="")
    assert any("content hash" in p for p in rec.problems())


def test_review_id_is_content_derived():
    assert _review().review_id == _review().review_id
    assert _review().review_id.startswith("rev-")
    assert _review(disposition=R.Disposition.REJECTED).review_id != _review().review_id


def test_only_accepted_permits_training():
    assert _review().trainable
    assert not _review(disposition=R.Disposition.REJECTED,
                       rationale="live credential in a committed document").trainable
    assert not _review(disposition=R.Disposition.REDACTED,
                       rationale="must be removed before use").trainable


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------

def test_registry_roundtrips(tmp_path):
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review())
    back = R.ReviewRegistry(tmp_path / "r.json")
    assert len(back.all()) == 1
    assert back.fingerprint() == reg.fingerprint()


def test_contradictory_disposition_is_refused(tmp_path):
    """Append-only: a reversal is a new record, not an overwrite."""
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review())
    with pytest.raises(R.ReviewError, match="Append-only"):
        reg.record(_review(disposition=R.Disposition.REJECTED,
                           rationale="changed my mind after closer reading"))


def test_registry_tampering_is_detected(tmp_path):
    import json
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review(disposition=R.Disposition.REJECTED,
                       rationale="live credential, must be removed"))
    p = tmp_path / "r.json"
    d = json.loads(p.read_text())
    d["reviews"][0]["disposition"] = "accepted"
    p.write_text(json.dumps(d))
    with pytest.raises(R.ReviewError, match="modified"):
        R.ReviewRegistry(p)


def test_lookup_binds_exact_text_only(tmp_path):
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review(sha=HASH))
    assert reg.for_document("d1", HASH) is not None
    assert reg.for_document("d1", "b" * 64) is None, \
        "a review of different text must not resolve an edited document"


def test_summary_counts_dispositions(tmp_path):
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review(doc_id="d1"))
    reg.record(_review(doc_id="d2", disposition=R.Disposition.REJECTED,
                       rationale="live credential, must be removed"))
    s = reg.summary()
    assert s["n_reviews"] == 2
    assert s["by_disposition"] == {"accepted": 1, "rejected": 1}


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------

def test_unreviewed_quarantined_document_is_unresolved():
    result = _scan()
    assert result.needs_review
    report = R.unresolved([("d1", HASH, result)], R.ReviewRegistry(autoload=False))
    assert report["n_unresolved"] == 1


def test_accepted_review_resolves_it(tmp_path):
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review(sha=HASH))
    report = R.unresolved([("d1", HASH, _scan())], reg)
    assert report["unresolved"] == []


def test_rejected_review_keeps_it_out(tmp_path):
    reg = R.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(_review(sha=HASH, disposition=R.Disposition.REJECTED,
                       rationale="live credential in committed documentation"))
    report = R.unresolved([("d1", HASH, _scan())], reg)
    assert report["n_unresolved"] == 1
    assert report["unresolved"][0]["disposition"] == "rejected"


def test_clean_document_needs_no_review():
    report = R.unresolved([("d1", HASH, _scan("# clean\nrun the tests\n"))],
                          R.ReviewRegistry(autoload=False))
    assert report["n_unresolved"] == 0


def test_assert_refuses_training_on_unreviewed_material():
    with pytest.raises(R.ReviewError, match="unresolved REVIEW"):
        R.assert_no_unreviewed([("d1", HASH, _scan())],
                               R.ReviewRegistry(autoload=False),
                               context="training partition")


def test_blocking_finding_is_not_a_review_question():
    """A BLOCK document is not quarantined; it must never reach this gate."""
    assert _scan("-----BEGIN " + "RSA PRIVATE KEY-----").blocked
