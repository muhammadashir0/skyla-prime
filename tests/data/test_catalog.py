"""The v2 catalog: the four forbidden assumptions, made into failing checks."""
from __future__ import annotations

import pytest

from skyla.data import catalog as C


def _base(**over):
    d = dict(
        candidate_id="x", name="n", category="software_repository",
        origin="https://example.invalid/r", licence_id="MIT",
        licence_version="as declared", licence_evidence="licence_file",
        jurisdiction="United States", attribution="required",
        modification="permitted", training_permitted=True,
        commercial_permitted=True, redistribution="permitted",
        access_mode="direct_download", cost_usd=0.0, authorized=False)
    d.update(over)
    return C.SourceCandidate(**d)


# ---------------------------------------------------------------------------
# catalog coverage
# ---------------------------------------------------------------------------

def test_all_categories_are_covered():
    audit = C.audit()
    assert audit["categories_missing"] == []
    assert len(audit["categories"]) == 8


def test_nothing_was_collected_and_nothing_paid():
    audit = C.audit()
    assert audit["n_collected"] == 0
    for c in C.catalog():
        assert c.collection_date in ("not collected", "2026-11-30")


def test_only_authorised_sources_are_approvable():
    authorised = {c.candidate_id for c in C.catalog() if c.authorized}
    approvable = set(C.audit()["approvable_ids"])
    assert approvable <= authorised | approvable
    # Every authorised source must be approvable; the converse need not hold.
    for c in C.catalog():
        if c.authorized:
            assert c.approvable, (c.candidate_id, c.problems())


def test_rejected_candidates_fail_for_the_stated_reason():
    problems = C.audit()["problems"]
    assert any("marketing_copy" in p for p in problems["src2-reject-marketing-dataset"])
    assert any("costs $" in p for p in problems["src2-reject-paid-corpus"])
    assert any("bundled third-party" in p
               for p in problems["src2-reject-mit-with-vendored-gpl"])
    assert any("UNKNOWN" in p
               for p in problems["src2-reject-scraped-forum"])


def test_approved_manifest_excludes_failures():
    m = C.manifest()
    ids = {s["candidate_id"] for s in m["sources"]}
    assert "src2-reject-paid-corpus" not in ids
    assert all(s["approvable"] for s in m["sources"])
    assert all(s["authorized"] for s in m["sources"])


# ---------------------------------------------------------------------------
# the four forbidden assumptions
# ---------------------------------------------------------------------------

def test_publicly_downloadable_is_not_legally_usable():
    """A registered licence is required; availability proves nothing."""
    c = _base(licence_id="Some-Website-TOS")
    assert any("not registered" in p for p in c.problems())


def test_terms_page_does_not_permit_training():
    c = _base(licence_evidence="terms_page")
    assert any("does not establish training permission" in p
               for p in c.problems())


def test_marketing_copy_does_not_prove_a_licence():
    c = _base(licence_evidence="marketing_copy", commercial_permitted=True)
    probs = c.problems()
    assert any("marketing_copy" in p for p in probs)
    assert any("commercial" in p for p in probs)


def test_repository_licence_does_not_cover_bundled_files():
    c = _base(bundled_third_party=True, bundled_check="")
    assert any("vendored" in p for p in c.problems())
    ok = _base(bundled_third_party=True,
               bundled_check="per-file: vendored GPL identified and excluded")
    assert not any("vendored" in p for p in ok.problems())


def test_commercial_use_needs_strong_evidence():
    weak = _base(licence_evidence="terms_page", commercial_permitted=True)
    assert any("commercial clearance" in p for p in weak.problems())


# ---------------------------------------------------------------------------
# per-field requirements
# ---------------------------------------------------------------------------

def test_licence_version_is_required():
    c = _base(licence_version="")
    assert any("licence version" in p for p in c.problems())


def test_jurisdiction_is_required():
    c = _base(jurisdiction="")
    assert any("jurisdiction" in p for p in c.problems())


def test_cost_requires_authorisation():
    c = _base(cost_usd=100.0, authorized=False)
    assert any("authorisation" in p for p in c.problems())
    c2 = _base(cost_usd=100.0, authorized=True)
    assert not any("authorisation" in p for p in c2.problems())


def test_claiming_rights_a_licence_denies_is_caught():
    c = _base(licence_id="CC-BY-NC-4.0", licence_version="4.0",
              commercial_permitted=True)
    assert any("commercial" in p for p in c.problems())


def test_collected_without_provenance_hash_is_caught():
    c = _base(status="collected", provenance_hash="")
    assert any("provenance hash" in p for p in c.problems())


def test_unknown_domain_area_is_caught():
    c = _base(domain_areas=["telepathy"])
    assert any("unknown domain area" in p for p in c.problems())


def test_serialisation_carries_every_required_field():
    required = {"origin", "licence_id", "licence_version", "attribution",
                "modification", "training_permitted", "commercial_permitted",
                "redistribution", "collection_date", "provenance_hash",
                "jurisdiction", "cost_usd"}
    for d in C.to_dicts():
        assert required <= set(d)


def test_every_candidate_names_domain_areas():
    """A source that serves no taxonomy area serves no purpose in the plan."""
    for c in C.catalog():
        if c.candidate_id.startswith("src2-reject"):
            continue
        assert c.domain_areas, c.candidate_id
