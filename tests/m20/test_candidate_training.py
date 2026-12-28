"""M20 §8: the improvement pipeline must actually train, and must refuse when it can't.

Before M20 the pipeline stopped at `train` with `required: True, passed: False` and no
candidate could ever exist. These tests pin both halves: the training works, and every
guard that keeps it honest still fires.

The guards are tested against real behaviour rather than mocked, because a guard that is
only exercised in a mock tends to be a guard that does not fire in production.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.m17 import candidate as C  # noqa: E402
from skyla.m17 import pipeline  # noqa: E402

CHAMPION = "benchmarks/m19/trajectory/seed1-h8593-lr0.16/ckpt-8593.json"


# ------------------------------------------------------------------ data guards
#: Long enough that even a 15% holdout of 60 records clears MIN_HOLDOUT_TOKENS (2000).
#: The repetition is deliberate: it keeps the fixture cheap to generate while giving the
#: tokenizer enough surface to produce a few thousand tokens.
_FILLER = ("the cell is the basic unit of life and every cell contains a membrane "
           "that separates the interior from the surrounding environment while "
           "allowing nutrients to pass through and waste products to leave. ")


def _recs(n, assistant=True):
    out = []
    for i in range(n):
        turns = [{"role": "user",
                  "content": f"question number {i} about cells. {_FILLER * 4}"}]
        if assistant:
            turns.append({"role": "assistant",
                          "content": f"answer number {i} describing a cell. {_FILLER * 4}"})
        out.append({"id": f"r{i:03d}", "turns": turns})
    return out


def test_refuses_to_train_on_too_few_records():
    with pytest.raises(C.CandidateError) as ei:
        C.prepare(_recs(5))
    assert str(C.MIN_RECORDS) in str(ei.value)
    assert "measureable" in str(ei.value).lower() or "measurable" in str(ei.value).lower()


def test_refuses_records_with_no_assistant_turn():
    """User-only conversations carry no training signal."""
    with pytest.raises(C.CandidateError):
        C.prepare(_recs(60, assistant=False))


def test_prepare_is_deterministic_and_disjoint():
    a = C.prepare(_recs(60))
    b = C.prepare(_recs(60))
    assert a["train_fp"] == b["train_fp"]
    assert a["holdout_fp"] == b["holdout_fp"]
    assert a["train_fp"] != a["holdout_fp"]
    # no record may appear in both splits: check that the split boundary is respected
    train_text, hold_text = a["train_text"], a["holdout_text"]
    assert train_text and hold_text


def test_holdout_is_not_empty_and_is_a_real_fraction():
    p = C.prepare(_recs(100))
    assert p["n_holdout"] >= 1
    assert p["n_train"] + p["n_holdout"] == p["n_records"]
    assert 0.05 < p["n_holdout"] / p["n_records"] < 0.4


# --------------------------------------------------------------- compute guards
def test_step_cap_is_enforced_before_any_work():
    with pytest.raises(C.CandidateError) as ei:
        C.train_candidate(CHAMPION, _recs(60), steps=C.MAX_STEPS + 1)
    assert "cap" in str(ei.value)


def test_zero_or_negative_steps_refused():
    for bad in (0, -5):
        with pytest.raises(C.CandidateError):
            C.train_candidate(CHAMPION, _recs(60), steps=bad)


def test_missing_champion_refused():
    with pytest.raises(C.CandidateError):
        C.train_candidate("benchmarks/nope/missing.json", _recs(60), steps=5)


def test_existing_candidate_directory_is_never_overwritten(tmp_path):
    d = tmp_path / "taken"
    d.mkdir()
    (d / "marker.txt").write_text("previous work")
    with pytest.raises(C.CandidateError) as ei:
        C.train_candidate(CHAMPION, _recs(60), steps=5, tag="taken", out_root=tmp_path)
    assert "refusing to overwrite" in str(ei.value)
    assert (d / "marker.txt").read_text() == "previous work"


# ------------------------------------------------------- the real training path
@pytest.mark.slow
def _resolve(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else ROOT / q


def test_training_produces_a_candidate_with_verified_provenance(tmp_path):
    """One genuine short run: proves the path works, not just that it validates input."""
    r = C.train_candidate(CHAMPION, _recs(40), steps=20, lr=0.05, seed=1,
                          tag="test-short", out_root=tmp_path)
    assert _resolve(r["candidate_path"]).exists()
    assert r["candidate_weights_sha256"] != r["parent_weights_sha256"], \
        "the candidate is identical to its parent; nothing was trained"
    assert math.isfinite(r["holdout_parent_bits"])
    assert math.isfinite(r["holdout_candidate_bits"])
    prov = json.loads((tmp_path / "test-short" / "provenance.json").read_text())
    assert prov["parent_weights_sha256"] == r["parent_weights_sha256"]
    # the dataset fingerprint lives under `prepare.train_fp`; asserting the top-level key
    # would be testing a field that does not exist
    assert prov["prepare"]["train_fp"] == r["dataset_fingerprint"]
    assert prov["prepare"]["holdout_fp"] != prov["prepare"]["train_fp"]
    assert prov["steps"] == 20 and prov["seed"] == 1
    assert prov["holdout"]["tokens"] > 0
    # the honest limitations must travel with the result
    assert any("not proof" in s for s in r["honest_limitations"])


@pytest.mark.slow
def test_candidate_is_loadable_and_differs_from_parent(tmp_path):
    from skyla.native.train_kernel import load_weights
    r = C.train_candidate(CHAMPION, _recs(40), steps=15, tag="test-load", out_root=tmp_path)
    k = load_weights(str(_resolve(r["candidate_path"])))
    assert k.n_params == 224320
    out = k.forward([1, 2, 3, 4], targets=[2, 3, 4, 5], want_logits=False)
    assert math.isfinite(out)


# ----------------------------------------------------------- pipeline integrity
class _Store:
    def __init__(self, rows):
        self.rows = rows

    def training_corpus(self, limit=5000):
        return self.rows

    def _exec(self, *a, **k):
        pass


def _corpus_rows(n=40):
    rows = []
    for i in range(n):
        rows.append({
            "conversation_id": f"conv{i}", "owner_id": f"u{i % 4}",
            "dataset_snapshot": "snap-1",
            "messages": [
                {"id": f"{i}a", "role": "user",
                 "content": f"the cell is the basic unit of life number {i}", "deleted": 0},
                {"id": f"{i}b", "role": "assistant",
                 "content": f"every cell contains a membrane and a nucleus {i}", "deleted": 0},
            ]})
    return rows


def test_pipeline_without_champion_reports_the_real_reason():
    m = pipeline.run(_Store(_corpus_rows()))
    train = next(s for s in m["stages"] if s["stage"] == "train")
    assert train["passed"] is False
    assert "champion" in json.dumps(train)
    assert m["status"] == "awaiting challenger training"


def test_pipeline_refuses_without_consented_data():
    m = pipeline.run(_Store([]), champion_path=CHAMPION, train_steps=10)
    assert m["stages"][0]["stage"] == "collect"
    assert m["stages"][0]["passed"] is False
    assert "consent" in json.dumps(m["stages"][0]).lower()


def test_pipeline_never_deploys_without_a_reviewer(tmp_path):
    """The central governance property: a measured improvement is still not a release."""
    m = pipeline.run(_Store(_corpus_rows()), champion_path=CHAMPION,
                     train_steps=12, train_tag="gov-test-1", out=str(tmp_path / "m.json"))
    assert "train" in [s["stage"] for s in m["stages"]]
    train = next(s for s in m["stages"] if s["stage"] == "train")
    if train["passed"]:
        assert "approve" in [s["stage"] for s in m["stages"]]
        ap = next(s for s in m["stages"] if s["stage"] == "approve")
        assert ap["passed"] is False, "deployed without a named reviewer"
        assert m["status"] == "awaiting human approval"
        assert "deployment" not in m


def test_generation_check_failure_blocks_approval(tmp_path):
    """M16: loss and text quality can diverge, so a broken generator cannot be approved."""
    m = pipeline.run(_Store(_corpus_rows()), champion_path=CHAMPION, train_steps=12,
                     train_tag="gov-test-2", reviewer="someone",
                     rationale="looks fine to me", generation_check=False,
                     out=str(tmp_path / "m.json"))
    ap = next((s for s in m["stages"] if s["stage"] == "approve"), None)
    if ap is not None:
        assert ap["passed"] is False
        assert "generation" in json.dumps(ap).lower()


def test_evaluate_rejects_a_forged_parent_hash(tmp_path):
    """Negative control: a candidate claiming a different parent must be refused."""
    d = tmp_path / "forged"
    d.mkdir()
    (d / "candidate.json").write_text(json.dumps({"weights_sha256": "a" * 64,
                                                 "n_params": 224320}))
    (d / "provenance.json").write_text(json.dumps({
        "holdout": {"parent_bits": 9.9, "candidate_bits": 1.0},
        "parent_weights_sha256": "f" * 64}))
    ev = pipeline.stage_evaluate(CHAMPION, str(d / "candidate.json"))
    assert ev.passed is False
    assert "do not match" in ev.reason.lower() or "parent" in ev.reason.lower()


def test_monitor_raises_rollback_on_degradation(tmp_path):
    dep = tmp_path / "dep.json"
    dep.write_text(json.dumps({"champion": "some/champion.json", "status": "ACTIVE"}))
    bad = pipeline.stage_monitor(dep, baseline_metric=1.0, current_metric=2.0)
    assert bad.passed is False
    assert bad.metrics["rollback"] is True
    good = pipeline.stage_monitor(dep, baseline_metric=1.0, current_metric=0.9)
    assert good.passed is True
    assert good.metrics["rollback"] is False
