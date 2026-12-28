"""Protected evaluation sets: append-only, and un-protection is on the record."""
from __future__ import annotations

import pytest

from skyla.data import holdout


def _set(name="bench", docs=("d1", "d2"), **kw):
    return holdout.ProtectedSet(
        name=name, purpose="final evaluation",
        documents=[holdout.ProtectedDoc(doc_id=d, text_sha256=d + "-hash")
                   for d in docs], **kw)


def test_registration_persists(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    again = holdout.HoldoutRegistry.load(tmp_path / "h.json")
    assert [s.name for s in again.live()] == ["bench"]


def test_holdout_id_is_derived_from_content(tmp_path):
    a = holdout.HoldoutRegistry(tmp_path / "a.json").register(_set())
    b = holdout.HoldoutRegistry(tmp_path / "b.json").register(_set())
    assert a.holdout_id == b.holdout_id
    assert a.holdout_id.startswith("hold-")


def test_duplicate_live_name_is_refused(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    with pytest.raises(holdout.HoldoutError, match="already exists"):
        reg.register(_set())


def test_retirement_requires_a_reason(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    with pytest.raises(holdout.HoldoutError):
        reg.retire("bench", reason="  ")


def test_retired_set_is_no_longer_protected_but_is_retained(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    reg.retire("bench", reason="superseded by a larger holdout")
    assert reg.live() == []
    again = holdout.HoldoutRegistry.load(tmp_path / "h.json")
    assert len(again._sets) == 1
    assert again._sets[0].retirement_reason == "superseded by a larger holdout"
    assert not again.find_contamination(["d1"])["contaminated"]


def test_id_overlap_is_detected(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    found = reg.find_contamination(["d1", "other"])
    assert found["contaminated"]
    assert found["doc_id_hits"] == ["d1"]


def test_content_overlap_is_detected_without_id_overlap(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    text = "this exact text was protected"
    ps = holdout.ProtectedSet(
        name="bench2", purpose="e",
        documents=[holdout.ProtectedDoc(
            doc_id="elsewhere", text_sha256=holdout.sha256_text(text))])
    reg.register(ps)
    found = reg.find_contamination(["unrelated-id"], [text])
    assert found["contaminated"]
    assert found["content_hash_hits"]
    assert found["sets_involved"] == ["bench2"]
    assert not found["doc_id_hits"], "no id overlap should exist in this case"


def test_assert_clean_raises_with_the_holdout_named(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    with pytest.raises(holdout.HoldoutError) as exc:
        reg.assert_clean(["d1"], context="training")
    assert "bench" in str(exc.value)
    assert "training" in str(exc.value)


def test_assert_clean_passes_on_unrelated_input(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    reg.assert_clean(["x", "y"], ["some text"])


def test_summary_reports_no_document_text(tmp_path):
    reg = holdout.HoldoutRegistry(tmp_path / "h.json")
    reg.register(_set())
    s = reg.summary()
    assert s["n_sets"] == 1
    assert "documents" not in s["sets"][0]


def test_missing_registry_file_loads_empty(tmp_path):
    reg = holdout.HoldoutRegistry.load(tmp_path / "absent.json")
    assert reg.live() == []
    assert not reg.find_contamination(["anything"])["contaminated"]
