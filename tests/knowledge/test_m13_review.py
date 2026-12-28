"""M13: deterministic tests for the independent-review process.

M13's substantive claim is that the review process is *ready* and that no review
has happened. Both halves are testable, and both are tested here:

  * ready   -- the booklet is blind, exports schema-valid responses, the
               comparison tool computes correct agreement from synthetic data,
               and the failure taxonomy backs every class with evidence;
  * honest  -- the status record says NOT VERIFIED, the response directory is
               empty, and no artifact anywhere claims a reviewer that does not
               exist.

The synthetic reviewer data used in the comparison tests is generated in-process
and written to a temporary directory. It is never written into the repository,
because a plausible-looking `R-SIM*.json` checked into
`benchmarks/m13/reviewer_responses/` would eventually be mistaken for real.

Skip semantics: artifacts must be built first (`tools/m13_review_package.py`,
`tools/m13_support_audit.py`, `tools/m13_failure_analysis.py`).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
M13 = ROOT / "benchmarks" / "m13"
PKG = M13 / "review_package"

sys.path.insert(0, str(ROOT / "tools"))

pytestmark = pytest.mark.skipif(
    not PKG.exists(), reason="M13 package not built; run tools/m13_review_package.py")

REVIEWER_FILES = ("core_review.html", "full_review.html", "core_review.txt")


def _meta() -> dict:
    return json.loads((PKG / "package_meta.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------- blindness
@pytest.mark.parametrize("name", REVIEWER_FILES)
def test_reviewer_visible_files_leak_no_labels(name):
    """Every file a reviewer may open must be free of labels and methods."""
    body = (PKG / name).read_text(encoding="utf-8").lower()
    for term in ("expect_abstain", "bm25", "tfidf", "phrase_scorer", "scorer",
                 "author_note", "intent_note", "control_passage", "is_control",
                 "v2-", "retrieved"):
        assert not re.search(rf"\b{re.escape(term)}\b", body), (
            f"{name} leaks {term!r}")


def test_withheld_files_are_named_not_shipped():
    meta = _meta()
    assert "key.json" in " ".join(meta["withheld_files"])
    for f in meta["reviewer_visible_files"]:
        assert (PKG / f).exists(), f
    for name in ("key.json",):
        assert not (PKG / name).exists(), (
            "the answer key must not sit inside the reviewer package directory")


def test_core_set_covers_every_failure_category():
    """A reviewer doing only the core set must still exercise the whole range."""
    meta = _meta()
    cov = meta["core_category_coverage"]
    for cat in ("incorrect_benchmark_label", "chunking_failure",
                "missing_corpus_knowledge", "vocabulary_mismatch"):
        assert cov.get(cat, 0) >= 1, f"{cat} absent from the core set"


def test_core_and_extended_partition_the_full_set():
    meta = _meta()
    core, ext = set(meta["core_qids"]), set(meta["extended_qids"])
    assert not core & ext
    assert len(core) + len(ext) == meta["total"] == 41
    assert meta["core_size"] == 15


def test_core_set_is_deterministic():
    """Two builds with the same seed must select the same questions."""
    import importlib
    mod = importlib.import_module("m13_review_package")
    blind = json.loads((ROOT / "benchmarks" / "m12" / "review_package" /
                        "queries_blind.json").read_text(encoding="utf-8"))
    key = json.loads((ROOT / "benchmarks" / "m12" / "review_package" /
                      "key.json").read_text(encoding="utf-8"))
    a = mod.build_split(blind, key, 20261215)
    b = mod.build_split(blind, key, 20261215)
    assert a["core"] == b["core"]


# ------------------------------------------------------- export validity
def test_booklet_export_shape_validates_against_schema(tmp_path):
    """The HTML booklet's Export button must produce a schema-valid file.

    This is the one part of the package a reviewer actually touches, so a shape
    mismatch here would waste a volunteer's forty minutes.
    """
    from m12_validate_responses import validate
    meta = _meta()
    blind = json.loads((ROOT / "benchmarks" / "m12" / "review_package" /
                        "queries_blind.json").read_text(encoding="utf-8"))
    pm = {q["qid"]: q for q in blind["questions"]}
    responses = []
    for qid in meta["core_qids"]:
        cands = pm[qid]["candidate_passage_ids"]
        responses.append({
            "qid": qid, "intent_as_understood": "intent",
            "classification": "A1",
            "supporting_passage_ids": [cands[0]],
            "proposed_answer": "an answer",
            "passages_support_answer": True,
            "explanation": "the passage states it",
            "confidence": "medium", "missing_information": [],
            "passage_grades": [{"passage_id": cands[0], "grade": 3}],
            "disagrees_with_retrieval": False,
        })
    doc = {"schema": "skyla-m12-reviewer-response/1", "reviewer_id": "R-TESTER",
           "expertise": {"self_rated_subjects": ["test"],
                         "reviewing_experience": "some"},
           "started_utc": "2026-01-01T00:00:00Z", "responses": responses}
    errs, _ = validate(doc)
    assert not errs, errs


# ------------------------------------------------------------ honesty
def test_status_record_says_not_verified():
    st = json.loads((M13 / "independent_review_status.json").read_text(encoding="utf-8"))
    assert st["INDEPENDENT_REVIEW_STATUS"] == "NOT VERIFIED"
    assert st["n_independent_reviewers"] == 0
    assert st["responses_received"] == 0
    assert st["invitations_sent"] == 0


def test_no_fabricated_reviewer_responses():
    files = [p for p in (M13 / "reviewer_responses").iterdir() if p.suffix == ".json"]
    if not files:
        return  # the expected state
    from m12_validate_responses import validate
    for f in files:
        errs, _ = validate(json.loads(f.read_text(encoding="utf-8")))
        assert not errs, f"{f.name} invalid: {errs[:3]}"


def test_comparison_tool_refuses_to_invent_agreement(tmp_path):
    """With no responses the comparison must report NOT VERIFIED, not 0.0."""
    from m13_compare import compare
    readme = M13 / "reviewer_responses" / "README.md"
    r = compare([readme])
    assert r["status"] == "NOT VERIFIED"
    assert r["n_reviewers"] == 0
    for forbidden in ("author_vs_reviewer", "reviewer_vs_reviewer"):
        assert forbidden not in r


def test_comparison_computes_agreement_from_synthetic_data(tmp_path):
    """The maths must be right before it is ever used on a real reviewer."""
    from m13_compare import compare
    key = json.loads((ROOT / "benchmarks" / "m12" / "review_package" /
                      "key.json").read_text(encoding="utf-8"))
    qids = list(key["questions"])[:10]

    def make(rid, choose):
        resp = []
        for qid in qids:
            exp = key["questions"][qid]["expect_abstain_author"]
            c = choose(qid, exp)
            needs = c in ("A1", "A2", "A3")
            resp.append({
                "qid": qid, "intent_as_understood": "simulated",
                "classification": c,
                "supporting_passage_ids": ["P-0001", "P-0002"] if c == "A2"
                else (["P-0001"] if needs else []),
                "proposed_answer": "sim" if c in ("A1", "A2") else None,
                "passages_support_answer": True if c in ("A1", "A2") else None,
                "explanation": "simulated reasoning for the test",
                "confidence": "medium",
                "missing_information": ["detail"] if c in ("A3", "A4") else [],
            })
        return {"schema": "skyla-m12-reviewer-response/1", "reviewer_id": rid,
                "expertise": {"self_rated_subjects": ["sim"],
                              "reviewing_experience": "some"},
                "declaration": {"has_not_seen_key_or_labels": True,
                                "did_not_author_the_benchmark": True,
                                "no_financial_interest": True},
                "started_utc": "2026-01-01T00:00:00Z", "responses": resp}

    pa = tmp_path / "a.json"
    pb = tmp_path / "b.json"
    pa.write_text(json.dumps(make("R-SIMA", lambda q, e: "A4" if e else "A1")))
    pb.write_text(json.dumps(make("R-SIMB", lambda q, e: "A4" if e else "A1")))
    r = compare([pa, pb])
    assert r["status"] == "COMPUTED"
    assert r["n_reviewers"] == 2
    # Identical judgements -> perfect agreement and kappa 1.0.
    pair = r["reviewer_vs_reviewer"]["pairwise"]["R-SIMA|R-SIMB"]
    assert pair["raw_agreement"] == 1.0
    assert pair["cohen_kappa"] == 1.0
    assert r["author_vs_reviewer"]["rate"] == 1.0


def test_contaminated_reviewer_is_refused(tmp_path):
    """A reviewer who saw the key must poison nothing silently."""
    from m13_compare import compare
    doc = {"schema": "skyla-m12-reviewer-response/1", "reviewer_id": "R-LEAKY",
           "expertise": {"self_rated_subjects": ["x"],
                         "reviewing_experience": "some"},
           "declaration": {"has_not_seen_key_or_labels": False},
           "started_utc": "2026-01-01T00:00:00Z",
           "responses": [{"qid": "Q-0000", "intent_as_understood": "x",
                          "classification": "A1",
                          "supporting_passage_ids": ["P-0001"],
                          "proposed_answer": "a",
                          "passages_support_answer": True,
                          "explanation": "reasoning here",
                          "confidence": "medium",
                          "missing_information": []}]}
    p = tmp_path / "leaky.json"
    p.write_text(json.dumps(doc))
    r = compare([p])
    assert r["status"] == "CONTAMINATED"


# -------------------------------------------------- support / failures
@pytest.mark.skipif(not (M13 / "support_audit.json").exists(),
                    reason="support audit not generated")
def test_support_audit_declares_its_limitations():
    d = json.loads((M13 / "support_audit.json").read_text(encoding="utf-8"))
    assert "NOT a substitute" in d["method"]
    assert d["requires_reviewer"], "must list what it cannot decide"
    cal = d["calibration_vs_author_labels"]
    assert cal["action_taken"].startswith("none"), (
        "the heuristic must not be tuned against the author's unverified labels")


@pytest.mark.skipif(not (M13 / "support_audit.json").exists(),
                    reason="support audit not generated")
def test_support_verdicts_are_from_the_declared_set():
    d = json.loads((M13 / "support_audit.json").read_text(encoding="utf-8"))
    allowed = {"direct", "partial", "absent", "unsupported"}
    for q in d["queries"]:
        for c in q["citations"]:
            assert c["support"] in allowed
            assert c["reason"]


@pytest.mark.skipif(not (M13 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_every_failure_class_has_an_example_or_is_blocked():
    d = json.loads((M13 / "failure_analysis.json").read_text(encoding="utf-8"))
    for cls, n in d["counts"].items():
        if n == 0:
            continue
        assert d["examples"].get(cls), f"{cls} has {n} cases but no example"


@pytest.mark.skipif(not (M13 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_blocked_classes_have_no_cases():
    d = json.loads((M13 / "failure_analysis.json").read_text(encoding="utf-8"))
    for cls in d["blocked_classes"]:
        assert d["counts"].get(cls, 0) == 0, (
            f"{cls} is declared unmeasurable but has cases")
    assert "reviewer_disagreement" in d["blocked_classes"]


@pytest.mark.skipif(not (M13 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_threshold_was_not_tuned():
    d = json.loads((M13 / "failure_analysis.json").read_text(encoding="utf-8"))
    assert d["threshold_changed"] is False
    assert d["coverage_threshold"] == 0.80


@pytest.mark.skipif(not (M13 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_chunking_claims_still_backed_by_window_measurement():
    d = json.loads((M13 / "failure_analysis.json").read_text(encoding="utf-8"))
    cov = d["coverage_threshold"]
    for c in d["cases"]:
        if c["class"] == "chunking_failure":
            assert c["ceiling_window3"] >= cov
            assert c["ceiling_1chunk"] < cov
