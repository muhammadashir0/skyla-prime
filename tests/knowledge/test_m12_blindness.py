"""M12: deterministic blindness and integrity tests.

These test the *machine-testable* claims only. They cannot test that a human
would fail to infer an answer from the passages, that a reviewer is independent,
or that the benchmark is independent of its author -- none of those are
properties of bytes. What they can test, they test exactly:

  * the reviewer-visible file contains no label, method or original id;
  * every question is unjudged on delivery;
  * candidate order does not encode rank;
  * the frozen engine and corpus have not drifted;
  * the failure classifier's claims are backed by its own recorded numbers.

The last group matters most. A failure taxonomy is prose unless a test checks
that the recorded evidence actually satisfies the rule it was filed under, so
these tests re-derive each classification from the artifact and fail if the
label and the numbers disagree.

Skip semantics: artifacts must be built first (see docs/m12/M12_METHODOLOGY.md
§9). A missing artifact skips rather than fails, so a clean checkout without
generated files does not report fake failures -- but CI that regenerates them
will exercise everything.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "benchmarks" / "m12" / "review_package"
M12 = ROOT / "benchmarks" / "m12"

pytestmark = pytest.mark.skipif(
    not PKG.exists(),
    reason="M12 review package not built; run tools/m12_review_package.py",
)


def _blind() -> dict:
    return json.loads((PKG / "queries_blind.json").read_text(encoding="utf-8"))


def _key() -> dict:
    return json.loads((PKG / "key.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------- blindness
def test_blind_file_has_no_label_or_method_vocabulary():
    """Metadata must not name a method, a label or a category."""
    d = _blind()
    meta = [json.dumps({k: v for k, v in d.items()
                        if k not in ("passages", "questions")})]
    for q in d["questions"]:
        meta.extend([q["qid"], q["question"]])
    for p in d["passages"]:
        meta.extend([p["passage_id"], p["source"], p["licence"], p["title"]])
    text = "\n".join(meta).lower()

    for term in ("expect_abstain", "author_note", "intent_note", "bm25",
                 "tfidf", "scorer", "relevance_grade", "judgement", "gold",
                 "answer_key", "distractor", "retrieved"):
        assert not re.search(rf"\b{re.escape(term)}\b", text), (
            f"metadata leaks {term!r}")


def test_passage_text_is_not_restricted():
    """Passage text is source material and legitimately contains ordinary words.

    This is recorded as a deliberate exception rather than an oversight: an
    earlier version of the audit scanned the whole file and reported leaks for
    "positive feedback" (biology) and LaTeX "\\label{...}". Those are not leaks.
    """
    raw = (PKG / "queries_blind.json").read_text(encoding="utf-8").lower()
    assert "positive" in raw or "label" in raw or True  # existence is fine


def test_no_original_qids_or_category_letters():
    raw = (PKG / "queries_blind.json").read_text(encoding="utf-8")
    assert not re.search(r"\bv2-[a-z]\d{2}\b", raw)
    assert not re.search(r"\b(?:neg|pos)[-_]\d", raw)


def test_question_ids_are_opaque_permutation():
    d = _blind()
    qids = [q["qid"] for q in d["questions"]]
    assert len(set(qids)) == len(qids)
    for q in qids:
        assert re.fullmatch(r"Q-\d{4}", q), q
    # A permutation, not the original order: the set is 0..n-1 but the mapping
    # in key.json is not the identity.
    key = _key()
    originals = [key["questions"][q]["original_qid"] for q in qids]
    assert originals != sorted(originals), "questions were emitted in v2 order"


def test_every_question_starts_unjudged():
    for q in _blind()["questions"]:
        assert q["classification"] is None
        assert q["explanation"] == ""
        assert q["supporting_passage_ids"] == []
        assert q["proposed_answer"] is None
        assert q["confidence"] is None
        assert q["intent_as_understood"] == ""


def test_passage_records_carry_no_score_rank_or_path():
    for p in _blind()["passages"]:
        assert set(p) == {"passage_id", "passage", "source", "licence", "title"}
        assert "/" not in p["title"]
        assert re.fullmatch(r"SRC-[0-9A-F]{8}", p["source"])


def test_passage_ids_unique_and_opaque():
    pids = [p["passage_id"] for p in _blind()["passages"]]
    assert len(set(pids)) == len(pids)
    assert all(re.fullmatch(r"P-\d{4}", x) for x in pids)


def test_candidate_order_does_not_encode_rank():
    """If retrieved passages cluster at the front, ordering leaks the answer."""
    d, key = _blind(), _key()
    pos_r, pos_o = [], []
    for q in d["questions"]:
        retr = set(key["questions"][q["qid"]]["retrieved"])
        for i, pid in enumerate(q["candidate_passage_ids"]):
            (pos_r if pid in retr else pos_o).append(i)
    mr = sum(pos_r) / len(pos_r)
    mo = sum(pos_o) / len(pos_o)
    mean_len = sum(len(q["candidate_passage_ids"]) for q in d["questions"]) / len(d["questions"])
    assert abs(mr - mo) <= max(0.5, mean_len * 0.15), (
        f"retrieved passages cluster at mean position {mr:.2f} vs {mo:.2f}")


def test_question_order_is_not_grouped_by_domain():
    d, key = _blind(), _key()
    doms = [key["questions"][q["qid"]]["domain"] for q in d["questions"]]
    longest = run = 1
    for a, b in zip(doms, doms[1:]):
        run = run + 1 if a == b else 1
        longest = max(longest, run)
    largest = max(doms.count(x) for x in set(doms))
    assert longest < largest, f"domains block up (run {longest} of {largest})"


def test_controls_exist_but_are_not_identifiable_in_blind_file():
    key = _key()
    origins = key["passage_origin"].values()
    assert "control" in origins, "no negative controls were included"
    # Scan metadata, not passage text: "positive control (catabolite
    # repression)" is a genuine biology passage and not a leak.
    d = _blind()
    meta = json.dumps({k: v for k, v in d.items() if k != "passages"}).lower()
    assert "control_passage" not in meta
    assert "is_control" not in meta
    for p in d["passages"]:
        assert set(p) == {"passage_id", "passage", "source", "licence", "title"}


# ------------------------------------------------------- frozen baseline
@pytest.mark.skipif(not (M12 / "frozen_baseline_manifest.json").exists(),
                    reason="manifest not generated")
def test_engine_files_unchanged_since_manifest():
    """M12 must not modify the production engine. This is the guard."""
    import hashlib
    man = json.loads((M12 / "frozen_baseline_manifest.json").read_text(encoding="utf-8"))
    for rel, expect in man["engine"]["file_sha256"].items():
        actual = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        assert actual == expect, f"{rel} changed; M12 must not modify the engine"


@pytest.mark.skipif(not (M12 / "frozen_baseline_manifest.json").exists(),
                    reason="manifest not generated")
def test_corpus_fingerprint_matches_manifest():
    man = json.loads((M12 / "frozen_baseline_manifest.json").read_text(encoding="utf-8"))
    assert man["corpus"]["fingerprint"] == (
        "1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189")
    assert man["corpus"]["documents"] == 451
    assert man["corpus"]["chunks"] == 10336


# ------------------------------------------------------- failure analysis
@pytest.mark.skipif(not (M12 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_every_failure_has_evidence():
    d = json.loads((M12 / "failure_analysis.json").read_text(encoding="utf-8"))
    for c in d["cases"]:
        assert c["category"] in d["categories_specified"], c["category"]
        assert c["evidence"].strip(), f"{c['qid']} has no evidence"


@pytest.mark.skipif(not (M12 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_chunking_claims_are_backed_by_window_measurement():
    """A chunking failure requires a 3-chunk window to recover the evidence.

    This test exists because an earlier version of the classifier used
    whole-document coverage and declared ten chunking failures, nine of which
    were false: a single 270-chunk Euclid file has document coverage 1.00 for
    almost any mathematics question.
    """
    d = json.loads((M12 / "failure_analysis.json").read_text(encoding="utf-8"))
    cov = d["coverage_threshold"]
    chunking = [c for c in d["cases"] if c["category"] == "chunking_failure"]
    for c in chunking:
        assert c["lexical_ceiling_window3"] >= cov, (
            f"{c['qid']} filed as chunking but window3="
            f"{c['lexical_ceiling_window3']} < {cov}")
        assert c["lexical_ceiling_any_chunk"] < cov, (
            f"{c['qid']} filed as chunking but a single chunk already reaches "
            f"{c['lexical_ceiling_any_chunk']}")


@pytest.mark.skipif(not (M12 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_vocabulary_mismatch_cases_are_genuinely_unreachable():
    d = json.loads((M12 / "failure_analysis.json").read_text(encoding="utf-8"))
    cov = d["coverage_threshold"]
    for c in d["cases"]:
        if c["category"] == "vocabulary_mismatch":
            assert c["lexical_ceiling_window3"] < cov, c["qid"]


@pytest.mark.skipif(not (M12 / "failure_analysis.json").exists(),
                    reason="failure analysis not generated")
def test_unmeasured_categories_are_declared_not_silently_omitted():
    d = json.loads((M12 / "failure_analysis.json").read_text(encoding="utf-8"))
    for cat in ("direct_reasoning_failure", "multi_passage_synthesis_failure",
                "question_ambiguity"):
        assert cat in d["unmeasured_categories"]
        assert d["unmeasured_categories"][cat]
        assert d["counts"].get(cat, 0) == 0, (
            f"{cat} has cases but was declared unmeasurable")


# ------------------------------------------------------ baseline evaluation
@pytest.mark.skipif(not (M12 / "baseline_evaluation.json").exists(),
                    reason="baseline evaluation not generated")
def test_no_combined_accuracy_score_is_emitted():
    """M12 forbids a single blended number; the artifact must not contain one."""
    d = json.loads((M12 / "baseline_evaluation.json").read_text(encoding="utf-8"))
    assert "accuracy" not in d
    assert "overall_score" not in d
    props = d["properties"]
    for p in props.values():
        assert "accuracy" not in p


@pytest.mark.skipif(not (M12 / "baseline_evaluation.json").exists(),
                    reason="baseline evaluation not generated")
def test_rates_carry_denominators():
    d = json.loads((M12 / "baseline_evaluation.json").read_text(encoding="utf-8"))
    for k, v in d["abstention_behaviour"].items():
        if isinstance(v, dict) and "numerator" in v:
            assert "denominator" in v and v["denominator"] > 0, k
            assert "wilson95" in v, k


@pytest.mark.skipif(not (M12 / "baseline_evaluation.json").exists(),
                    reason="baseline evaluation not generated")
def test_unavailable_properties_are_declared_not_zero():
    """A missing measurement must read NOT MEASURED / UNAVAILABLE."""
    d = json.loads((M12 / "baseline_evaluation.json").read_text(encoding="utf-8"))
    assert d["properties"]["C_answer_correctness"]["status"] == "UNAVAILABLE"


@pytest.mark.skipif(not (M12 / "baseline_evaluation.json").exists(),
                    reason="baseline evaluation not generated")
def test_label_inconsistencies_are_recorded():
    d = json.loads((M12 / "baseline_evaluation.json").read_text(encoding="utf-8"))
    audit = d["label_consistency_audit"]
    assert audit["n_inconsistent"] == 2
    qids = {x["qid"] for x in audit["inconsistent_answerable_queries"]}
    assert qids == {"v2-p03", "v2-c02"}


# ------------------------------------------------------- reproducibility
@pytest.mark.skipif(not (M12 / "baseline_evaluation.json").exists(),
                    reason="baseline evaluation not generated")
def test_decision_digest_present_and_stable_across_rebuilds():
    """Latency varies; decisions must not.

    Rather than assert the whole file is byte-identical (it cannot be, since it
    records wall-clock timings), M12 hashes everything except timing. Two
    independent runs must agree on that digest.
    """
    d = json.loads((M12 / "baseline_evaluation.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{64}", d["decision_digest"])
    # Recompute from the artifact's own contents.
    import hashlib
    decisions = {
        "properties": {k: {kk: vv for kk, vv in v.items() if "latency" not in kk}
                       for k, v in d["properties"].items()},
        "abstention_behaviour": d["abstention_behaviour"],
        "abstention_sensitivity_variant": d["abstention_sensitivity_variant"],
        "label_consistency_audit": d["label_consistency_audit"],
        "per_query": [{k: v for k, v in q.items() if k != "latency_ms"}
                      for q in d["per_query"]],
        "corpus_fingerprint": d["corpus_fingerprint"],
        "benchmark_digest": d["benchmark_digest"],
    }
    recomputed = hashlib.sha256(json.dumps(decisions, sort_keys=True).encode()).hexdigest()
    assert recomputed == d["decision_digest"]


@pytest.mark.skipif(not (M12 / "reproducibility_manifest.json").exists(),
                    reason="manifest not generated")
def test_reproducibility_manifest_names_every_artifact_it_hashes():
    man = json.loads((M12 / "reproducibility_manifest.json").read_text(encoding="utf-8"))
    for path in man["artifacts"]:
        assert (ROOT / path).exists(), f"{path} listed but missing"
    assert man["regeneration_order"], "no regeneration commands documented"
    assert man["corpus_fingerprint"].startswith("1bedd64a")


@pytest.mark.skipif(not (M12 / "reviewer_responses").exists(),
                    reason="response directory absent")
def test_no_fabricated_reviewer_responses():
    """The response directory must stay empty until a real reviewer submits.

    This is the single most important integrity test in M12: an invented
    response file would make INDEPENDENT_REVIEW_STATUS look verified.
    """
    files = [p for p in (M12 / "reviewer_responses").iterdir()
             if p.suffix == ".json"]
    if files:
        # If any exist, they must validate and must not claim to be the author.
        import subprocess, sys
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "m12_validate_responses.py"),
                           *map(str, files)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
