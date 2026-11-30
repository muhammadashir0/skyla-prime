"""The acquisition plan is checked, not asserted.

Requirement 5 says downloadable is not trainable, that no private user data may
be collected, and that nothing may be purchased without authorisation. A plan
document satisfies none of that. A plan the build path audits does.
"""
from __future__ import annotations

import pytest

from skyla.data import acquisition


def test_all_seven_categories_are_covered():
    audit = acquisition.audit_plan()
    assert audit["categories_missing"] == []
    assert len(audit["categories"]) == 7


def test_every_candidate_passes_its_own_audit():
    audit = acquisition.audit_plan()
    assert audit["problems"] == {}, audit["problems"]
    assert audit["ok"]


def test_nothing_has_actually_been_collected():
    assert acquisition.audit_plan()["n_collected"] == 0
    for c in acquisition.plan():
        assert c.status == "proposed"
        assert c.collection_date == "not collected"


def test_no_candidate_claims_rights_its_licence_denies():
    for c in acquisition.plan():
        rights = acquisition.licenses.get(c.licence_id).rights
        if c.commercial == "yes":
            assert rights.commercial_use, c.candidate_id


def test_a_claim_of_commercial_use_under_a_noncommercial_licence_is_caught():
    bad = acquisition.Candidate(
        candidate_id="x", name="n", category="documentation",
        origin="somewhere", licence_id="CC-BY-NC-4.0", attribution="required",
        redistribution="permitted", modification="permitted",
        commercial="yes", public_origin_confirmed=True)
    assert any("commercial" in p for p in bad.problems())


def test_an_unregistered_licence_is_caught():
    bad = acquisition.Candidate(
        candidate_id="x", name="n", category="source_code",
        origin="somewhere", licence_id="SOME-UNVERIFIED-1.0",
        attribution="?", redistribution="?", modification="?",
        commercial="no", public_origin_confirmed=True)
    assert any("not in the registry" in p for p in bad.problems())


def test_an_unconfirmed_public_origin_is_caught():
    bad = acquisition.Candidate(
        candidate_id="x", name="n", category="public_domain_text",
        origin="unknown", licence_id="PD-US", attribution="none",
        redistribution="permitted", modification="permitted",
        commercial="yes", public_origin_confirmed=False)
    assert any("not confirmed public" in p for p in bad.problems())


def test_private_user_data_is_not_a_category():
    for prohibited in ("private_user_data", "credentials", "personal_data"):
        assert prohibited not in acquisition.CATEGORIES


def test_no_candidate_mentions_a_purchase():
    """No entry may depend on buying access; none is authorised."""
    for c in acquisition.plan():
        blob = (c.origin + c.notes + " ".join(c.restrictions)).lower()
        for word in ("subscription", "purchase required", "paid access"):
            assert word not in blob, c.candidate_id


def test_paid_iso_standards_are_explicitly_excluded():
    ref = [c for c in acquisition.plan() if c.category == "reference_data"]
    assert ref
    assert any("paid" in r.lower() or "purchase" in r.lower()
               for c in ref for r in c.restrictions)


def test_evaluation_only_sources_are_protected_sources():
    evals = [c for c in acquisition.plan() if c.category == "evaluation_only"]
    assert evals
    for c in evals:
        assert any("holdout" in r.lower() or "never enter training" in r.lower()
                   for r in c.restrictions)


def test_plan_serialises_with_every_required_field():
    required = {"candidate_id", "name", "category", "origin", "licence_id",
                "attribution", "redistribution", "modification", "commercial",
                "restrictions", "collection_date", "provenance_hash", "status"}
    for d in acquisition.to_dicts():
        assert required <= set(d)
        assert d["origin"]
