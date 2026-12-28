"""The source registry: provenance is mandatory, and prohibition is categorical."""
from __future__ import annotations

import copy

import pytest

from skyla.data import sources


def test_internal_registry_id_is_stable():
    assert sources.internal_sources().registry_id() == "srcreg-02bc9e25c339"


def test_four_internal_sources_are_registered():
    reg = sources.internal_sources()
    assert len(reg.all()) == 4
    assert {s.name for s in reg.all()} == {
        "skyla-docs", "skyla-scripts", "skyla-tests", "skyla-source"}


def test_every_source_is_eligible():
    for s in sources.internal_sources().all():
        assert s.problems() == [], s.problems()


def test_every_source_carries_full_provenance():
    for s in sources.internal_sources().all():
        d = s.as_dict()
        for key in ("origin", "collection_method", "collected_on",
                    "provenance_hash", "licence_id", "reviewed_by"):
            assert d.get(key), f"{s.name} missing {key}"


def test_prohibited_categories_are_rejected():
    reg = sources.internal_sources()
    good = reg.all()[0]
    for prohibited in sources.PROHIBITED_CATEGORIES:
        bad = copy.deepcopy(good)
        bad.category = prohibited
        assert bad.problems(), f"{prohibited} was accepted"


def test_private_user_data_cannot_be_registered():
    assert "private_user_data" in sources.PROHIBITED_CATEGORIES
    reg = sources.internal_sources()
    s = copy.deepcopy(reg.all()[0])
    s.category = "private_user_data"
    s.name = "scraped-user-chats"
    with pytest.raises(ValueError):
        reg.add(s)


def test_unknown_licence_source_is_reported():
    reg = sources.internal_sources()
    s = copy.deepcopy(reg.all()[0])
    s.licence_id = "UNKNOWN"
    with pytest.raises(ValueError):
        reg.add(s)


def test_group_identity_is_stable_and_distinct():
    groups = [s.group_identity() for s in sources.internal_sources().all()]
    assert len(set(groups)) == len(groups)
    assert all(groups)


def test_group_identity_groups_by_category_and_origin():
    """Two collection rounds over one origin must not land in two partitions."""
    reg = sources.internal_sources()
    a = reg.all()[0]
    b = copy.deepcopy(a)
    b.name = "skyla-docs-round2"
    b.collected_on = "2026-02-01"
    assert b.group_identity() == a.group_identity()


def test_missing_origin_is_reported():
    reg = sources.internal_sources()
    s = copy.deepcopy(reg.all()[0])
    s.name = "no-origin"
    s.origin = ""
    assert any("origin" in p for p in s.problems())


def test_unregistered_source_lookup_returns_none():
    assert sources.internal_sources().get("src-nonexistent") is None


def test_require_raises_for_unknown_source():
    with pytest.raises(KeyError):
        sources.internal_sources().require("src-nonexistent")


def test_manifest_records_every_source():
    reg = sources.internal_sources()
    man = reg.manifest()
    assert len(man["sources"]) == len(reg.all())
    assert man["registry_id"] == reg.registry_id()
