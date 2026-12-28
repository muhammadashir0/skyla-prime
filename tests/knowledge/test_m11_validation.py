"""Milestone 11: the validation record must stay honest and reproducible.

These tests protect two different kinds of claim, and it is worth being explicit
about why each is tested rather than trusted.

The **review package** claims to be blind. A reviewer's independence is worth
nothing if the file they grade leaks which method produced which passage, so the
leak audit is a test, not a paragraph in a README. If someone later adds a field
to the package builder for their own convenience, these tests fail.

The **refutation ledger** claims that six specific signals were measured and
found wanting. That claim is only useful if it can be re-derived, so the tests
assert the *shape* of the recorded evidence (the decisive corpus ceiling, the
separation failures) rather than hard-coding prose. Where a probe's verdict is
"REFUTED" the test insists the underlying numbers actually fail to separate --
otherwise the ledger could quietly record a refutation of something that works.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "benchmarks" / "m11" / "review_package"
LEDGER = ROOT / "benchmarks" / "m11" / "refutation_ledger.json"

pytestmark = pytest.mark.skipif(
    not PKG.exists() or not LEDGER.exists(),
    reason="M11 artifacts not built; run tools/m11_review_package.py "
           "and tools/m11_signal_probe.py",
)


def _blind():
    return json.loads((PKG / "queries_blind.json").read_text(encoding="utf-8"))


def _key():
    return json.loads((PKG / "key.json").read_text(encoding="utf-8"))


def _ledger():
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def _candidates():
    return [c for q in _blind()["queries"] for c in q["candidates"]]


# ---------------------------------------------------------------- blindness
def test_blind_file_never_names_a_method():
    raw = (PKG / "queries_blind.json").read_text(encoding="utf-8").lower()
    for method in ("bm25", "tfidf", "phrase_scorer"):
        assert method not in raw, f"method name {method!r} leaked into blind file"


def test_blind_file_carries_no_paths_or_scores():
    cands = _candidates()
    for c in cands:
        assert "path" not in c
        assert "score" not in c
        assert "rank" not in c
        assert "char_range" not in c
        # provenance the reviewer needs, and nothing that fingerprints a method
        assert set(c) <= {"candidate", "passage", "source", "licence",
                          "grade", "answers_query", "sufficient",
                          "reviewer_note"}


def test_source_ids_are_opaque_hashes():
    for c in _candidates():
        assert re.fullmatch(r"SRC-[0-9A-F]{6}", c["source"]), c["source"]


def test_candidate_ids_are_opaque_and_unique():
    cands = _candidates()
    ids = [c["candidate"] for c in cands]
    assert len(set(ids)) == len(ids)
    for cid in ids:
        assert re.fullmatch(r"C-\d{4}", cid), cid


def test_author_intent_is_not_shown_to_the_reviewer():
    """The reviewer must form their own view of what the question asks.

    This is the single most important property of the package: M10's central
    error was the author deciding in advance which questions were answerable.
    """
    data = _blind()
    raw = (PKG / "queries_blind.json").read_text(encoding="utf-8")
    assert "intent_note" not in raw
    assert "abstention_expected_by_author" not in raw
    for q in data["queries"]:
        assert q["intent"] == ""
        assert q["corpus_can_answer"] is None
        assert q["abstention_appropriate"] is None


def test_every_candidate_starts_ungraded():
    for c in _candidates():
        assert c["grade"] is None
        assert c["answers_query"] is None
        assert c["sufficient"] is None


def test_pool_is_shuffled_not_grouped_by_method():
    key = _key()["candidates"]
    seq = [key[c["candidate"]]["method"] for c in _candidates()]
    longest = run = 1
    for a, b in zip(seq, seq[1:]):
        run = run + 1 if a == b else 1
        longest = max(longest, run)
    # With 4 methods a random order gives runs of ~1; 6 is generous headroom.
    assert longest <= 6, f"methods appear in blocks (run of {longest})"


def test_key_covers_every_candidate():
    key = _key()["candidates"]
    for c in _candidates():
        assert c["candidate"] in key


def test_negative_controls_are_present():
    """Without controls the sheet cannot detect a reviewer grading at random."""
    methods = {v["method"] for v in _key()["candidates"].values()}
    assert "CONTROL" in methods


def test_reviewer_is_told_not_to_open_the_key():
    text = (PKG / "REVIEW_INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "DO NOT OPEN" in text
    assert "key.json" in text


# ------------------------------------------------------------------ ledger
def test_ledger_records_the_immutable_corpus():
    led = _ledger()
    assert led["corpus_fingerprint"].startswith("1bedd64a")
    assert led["n_documents"] == 451
    assert led["n_chunks"] == 10336


def test_baseline_reproduces_the_shipped_gate():
    """If this drifts, the ledger is comparing against a moving reference."""
    base = _ledger()["probes"]["baseline_m10_gate"]
    assert base["positives_admitted"] == "10/28"
    assert base["negatives_leaked"] == "1/13"


def test_corpus_ceiling_is_the_decisive_finding():
    ceil = _ledger()["probes"]["corpus_ceiling"]
    assert ceil["unreachable_positives"] == 18
    # The gap is ordinary question vocabulary, not missing subject matter.
    assert ceil["missing_term_share"]["present_but_not_co_located"] > 0.75
    assert ceil["missing_term_share"]["absent_from_corpus"] < 0.10


def test_idf_refutation_is_real_not_narrative():
    """IDF was the M10 assumption. The ledger must show it cannot separate.

    An earlier draft of this test asserted that frame words have *lower* IDF
    than topic words -- a tidy story that the measurements do not support
    (frame median 5.54, topic median 5.08). The honest claim is stronger and
    less flattering: the ranges overlap almost entirely, so IDF is simply not
    a content/scaffolding discriminator in either direction.
    """
    p = _ledger()["probes"]["idf_discriminator"]
    assert p["separates"] is False
    f_lo, f_hi = p["frame_range"]
    c_lo, c_hi = p["topic_range"]
    assert f_lo < c_hi and c_lo < f_hi, "ranges must overlap for this refutation"
    # Most frame words sit below the topic median: the separation is absent,
    # not merely reversed.
    n_below, n_total = p["frame_terms_below_topic_median"].split("/")
    assert int(n_below) / int(n_total) < 0.9


def test_document_spread_refutation_is_real():
    p = _ledger()["probes"]["document_spread"]
    assert p["separates"] is False


def test_every_probe_states_a_verdict():
    for name, probe in _ledger()["probes"].items():
        assert probe.get("verdict"), f"probe {name} has no verdict"


def test_no_probe_claims_success():
    """M11 found no working replacement. If one appears, this test should fail
    so that the claim gets re-examined rather than silently inherited."""
    for name, probe in _ledger()["probes"].items():
        if name == "baseline_m10_gate":
            continue
        verdict = probe["verdict"]
        assert verdict.startswith(("REFUTED", "DECISIVE")), (
            f"probe {name} claims something other than refutation: {verdict}")


def test_window_relaxation_gains_nothing():
    """Windowing was the conservative repair; it must stay honestly reported.

    At K=2, 3 and 4 it admits exactly the shipped gate's set. A future change
    that makes windowing "work" would mean the ledger's verdict is stale, and
    this test should then fail loudly rather than let the claim rot.
    """
    p = _ledger()["probes"]["coverage_relaxation"]
    baseline = _ledger()["probes"]["baseline_m10_gate"]["admitted_qids"]
    for k in ("window_k2", "window_k3", "window_k4"):
        assert p[k]["admitted_qids"] == baseline, (
            f"{k} no longer matches the shipped gate; re-examine the verdict")
        assert p[k]["negatives_leaked"] == "1/13"


def test_document_relaxation_is_refuted_by_leaks_not_by_recall():
    """The document-level probe DOES recover questions. It is refuted because
    of what it costs, and the ledger and report must not overstate the cost
    argument as a recall argument."""
    p = _ledger()["probes"]["coverage_relaxation"]["document_level"]
    assert p["positives_admitted"] == "18/28"   # better than baseline's 10/28
    assert p["negatives_leaked"] == "4/13"      # ...and that is why it loses
    for qid in ("v2-n03", "v2-n07", "v2-n09", "v2-n12"):
        assert qid in p["leaked_qids"]
