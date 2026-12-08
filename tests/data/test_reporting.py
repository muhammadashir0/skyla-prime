"""The v2 report: eleven distributions, and a refusal to invent a human score."""
from __future__ import annotations

import json

import pytest

from skyla.data import corpus_sets as CS
from skyla.data import registry, reporting, review
from skyla.data.registry import Record
from skyla.data.sources import internal_sources

QUARANTINE = "# config\npassword = notarealpassword9\n"


def _dv(tmp_path, texts, dataset="skyla-report-test"):
    src = internal_sources().all()[0]
    recs = [Record(doc_id=f"d{i}", source_id=src.source_id, path=f"f{i}.py",
                   licence_id="MIT", text=t) for i, t in enumerate(texts)]
    dv = CS._split_and_build(recs, dataset=dataset,
                             src_registry=internal_sources(), seed=3,
                             ratios=CS.Ratio(val=0.2, test=0.2, protected=0.0))
    registry.store(dv, root=tmp_path / "datasets")
    return registry.load(tmp_path / "datasets" / dv.dataset / dv.version)


def test_report_has_every_required_distribution(tmp_path):
    dv = _dv(tmp_path, ["def a():\n    return 1\n" * 5, "x = 2\n" * 40])
    rep = reporting.build(dv, reviews=review.ReviewRegistry(autoload=False))
    d = rep["documents"]
    for key in ("by_domain", "by_area", "by_source", "by_licence", "language",
                "length"):
        assert key in d, key
    assert "exact" in rep["duplication"]
    assert "near" in rep["duplication"]
    assert "quarantine" in rep
    assert "completeness" in rep
    assert rep["documents"]["n"] == 2


def test_human_review_is_not_assessed_without_a_reviewer(tmp_path):
    dv = _dv(tmp_path, ["x = 1\n" * 20])
    rep = reporting.build(dv, reviews=review.ReviewRegistry(autoload=False))
    assert rep["human_review"]["status"] == reporting.NOT_ASSESSED
    assert "oracle" in rep["human_review"]["reason"]


def test_human_review_still_refuses_after_a_secret_review(tmp_path):
    """A disposition on a secret finding is not a factual assessment."""
    texts = [QUARANTINE, "x = 1\n" * 20]
    dv = _dv(tmp_path, texts)
    reg = review.ReviewRegistry(tmp_path / "r.json", autoload=False)
    from skyla.data.ids import sha256_text
    target = next(r for r in dv.records if r.text == QUARANTINE)
    reg.record(review.ReviewRecord(
        doc_id=target.doc_id, text_sha256=sha256_text(QUARANTINE),
        disposition=review.Disposition.ACCEPTED, reviewer="r",
        rationale="placeholder value in an example, not a real credential"))
    rep = reporting.build(dv, reviews=reg)
    assert rep["human_review"]["status"] == "PARTIALLY_ASSESSED"
    assert "not a factual" in rep["human_review"]["reason"]


def test_governance_score_carries_its_scope_limitation(tmp_path):
    dv = _dv(tmp_path, ["x = 1\n" * 20])
    rep = reporting.build(dv)
    note = rep["governance_score"]["note"]
    assert "nothing about semantic correctness" in note
    assert "intelligence" in note


def test_quarantine_section_lists_every_flagged_document(tmp_path):
    dv = _dv(tmp_path, [QUARANTINE, "x = 1\n" * 20])
    rep = reporting.build(dv, reviews=review.ReviewRegistry(autoload=False))
    q = rep["quarantine"]
    assert q["n_documents"] == 1
    assert q["n_unreviewed"] == 1
    target = next(r for r in dv.records if r.text == QUARANTINE)
    assert target.doc_id in q["excluded_from_training"]
    assert q["documents"][0]["trainable"] is False
    assert "assignment_unquoted" in q["documents"][0]["rules"]


def test_quarantine_section_shows_an_accepted_review(tmp_path):
    dv = _dv(tmp_path, [QUARANTINE, "x = 1\n" * 20])
    from skyla.data.ids import sha256_text
    target = next(r for r in dv.records if r.text == QUARANTINE)
    reg = review.ReviewRegistry(tmp_path / "r.json", autoload=False)
    reg.record(review.ReviewRecord(
        doc_id=target.doc_id, text_sha256=sha256_text(QUARANTINE),
        disposition=review.Disposition.ACCEPTED, reviewer="r",
        rationale="placeholder value in a documented example"))
    q = reporting.build(dv, reviews=reg)["quarantine"]
    assert q["n_unreviewed"] == 0
    assert q["documents"][0]["trainable"] is True


def test_exact_duplication_is_counted(tmp_path):
    dv = _dv(tmp_path, ["same text here\n" * 10, "same text here\n" * 10,
                        "different\n" * 10])
    rep = reporting.build(dv)
    ex = rep["duplication"]["exact"]
    assert ex["n_duplicate_groups"] == 1
    assert ex["n_redundant_documents"] == 1


def test_language_section_states_it_is_an_inventory(tmp_path):
    dv = _dv(tmp_path, ["the quick brown fox jumps over the lazy dog\n" * 8])
    lang = reporting.build(dv)["documents"]["language"]
    assert lang["dominant_script_per_document"] == {"latin": 1}
    assert "not multilingual competency" in lang["caveat"]


def test_language_distribution_reports_a_non_latin_script(tmp_path):
    dv = _dv(tmp_path, ["\u4f60\u597d\u4e16\u754c\u3002\u8fd9\u662f\u4e00\u4e2a\u6d4b\u8bd5\u3002" * 12])
    lang = reporting.build(dv)["documents"]["language"]
    assert "han" in lang["dominant_script_per_document"]


def test_length_buckets_separate_stubs_from_prose(tmp_path):
    dv = _dv(tmp_path, ["a\n", "word " * 700, "word " * 2500])
    length = reporting.build(dv)["documents"]["length"]
    buckets = length["buckets"]
    assert buckets["<50"] == 1
    assert buckets["600-1999"] == 1
    assert buckets[">=2000"] == 1
    assert sum(buckets.values()) == 3
    assert length["words"]["max"] == 2500


def test_volume_is_labelled_as_cost_not_quality(tmp_path):
    dv = _dv(tmp_path, ["x = 1\n" * 20])
    rep = reporting.build(dv)
    assert "reports as cost" in rep["volume_is_not_quality"]["note"].lower() or \
        "reported as cost" in rep["volume_is_not_quality"]["note"]
    assert "score" not in rep["volume_is_not_quality"]


def test_completeness_names_provenance_gaps(tmp_path):
    dv = _dv(tmp_path, ["x = 1\n" * 20])
    c = reporting.build(dv)["completeness"]
    assert c["n_documents"] == 1
    assert isinstance(c["fully_attributed"], bool)


def test_report_is_json_serialisable(tmp_path):
    dv = _dv(tmp_path, ["x = 1\n" * 20, QUARANTINE])
    json.dumps(reporting.build(dv))


def test_report_never_contains_a_secret_value(tmp_path):
    dv = _dv(tmp_path, [QUARANTINE, "x = 1\n" * 20])
    blob = json.dumps(reporting.build(dv, reviews=review.ReviewRegistry(autoload=False)))
    assert "notarealpassword9" not in blob


def test_unverified_licences_are_counted(tmp_path):
    src = internal_sources().all()[0]
    recs = [Record(doc_id=f"d{i}", source_id=src.source_id, path=f"f{i}.py",
                   licence_id=("" if i == 0 else "MIT"), text="x = 1\n" * 20)
            for i in range(3)]
    dv = CS._split_and_build(recs, dataset="skyla-lic", src_registry=internal_sources(),
                             seed=3, ratios=CS.Ratio(val=0.2, test=0.2, protected=0.0))
    lic = reporting.build(dv)["documents"]["by_licence"]
    assert lic["n_unverified"] == 1
    assert lic["by_licence"]["UNKNOWN"] == 1
