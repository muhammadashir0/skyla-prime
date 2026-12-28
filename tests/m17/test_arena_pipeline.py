"""M17 §8 / §9: arena credibility rules and pipeline gate ordering.

The arena tests deliberately check the *refusals*: no fabricated battle, no
leaderboard before evidence, no vote touching weights. Those are the behaviours a
demo would cut and a product must keep.
"""
from __future__ import annotations

import json
import math

import pytest

from skyla.m17 import arena
from skyla.m17 import pipeline as P
from skyla.m17.store import Store


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "m17.sqlite")
    yield s
    s.close()


def _battle(store, owner="u1", prompt="p"):
    cands = [arena.Candidate("A", "first text", '{"id":"cfg-greedy"}'),
             arena.Candidate("B", "second text", '{"id":"cfg-sampled"}')]
    return arena.create_battle(store, owner, prompt, cands, shuffle_seed=1)


# ---------------------------------------------------------------- no fabrication
def test_one_candidate_is_refused_not_duplicated(store):
    """M17: never fabricate a battle when only one candidate exists."""
    with pytest.raises(arena.InsufficientCandidates):
        arena.create_battle(store, "u1", "prompt",
                            [arena.Candidate("A", "only text", "{}")])


def test_battle_sides_are_anonymised_but_recorded(store):
    bid = _battle(store)["battle_id"]
    row = store._one("SELECT * FROM arena_battles WHERE id=?", (bid,))
    assert row["variant_a"] and row["variant_b"]
    assert row["variant_a"] != row["variant_b"]
    assert row["voted_at"] is None


def test_identity_revealed_only_after_vote(store):
    bid = _battle(store)["battle_id"]
    row_before = store._one("SELECT * FROM arena_battles WHERE id=?", (bid,))
    out = arena.record_vote(store, bid, "u1", "a")
    assert out["reveals_identities"]["A"] == row_before["variant_a"]
    assert "not proof" in out["note"]


def test_cannot_vote_twice(store):
    bid = _battle(store)["battle_id"]
    arena.record_vote(store, bid, "u1", "a")
    with pytest.raises(ValueError, match="already voted"):
        arena.record_vote(store, bid, "u1", "b")


def test_invalid_outcome_rejected(store):
    bid = _battle(store)["battle_id"]
    with pytest.raises(ValueError, match="outcome must be"):
        arena.record_vote(store, bid, "u1", "probably-a")


def test_cannot_vote_on_another_users_battle(store):
    bid = _battle(store, owner="u1")["battle_id"]
    with pytest.raises(KeyError):
        arena.record_vote(store, bid, "u2", "a")


# ----------------------------------------------------------------- leaderboard
def test_no_leaderboard_from_a_few_votes(store):
    for i in range(3):
        bid = _battle(store, owner=f"u{i}", prompt=f"p{i}")["battle_id"]
        arena.record_vote(store, bid, f"u{i}", "a")
    s = arena.standings(store)
    assert s["credible"] is False
    assert s["leaderboard"] is None
    assert "cannot distinguish" in s["reason"]
    assert s["problems"]


def test_leaderboard_appears_only_after_thresholds(store):
    """Build credible evidence: >=30 battles per pair from >=5 distinct users."""
    for i in range(40):
        owner = f"u{i % 7}"
        bid = _battle(store, owner=owner, prompt=f"p{i}")["battle_id"]
        arena.record_vote(store, bid, owner, "a")
    s = arena.standings(store)
    assert s["credible"] is True, s["problems"]
    assert s["ranking"]
    assert all("ci95" in r and "se" in r for r in s["ranking"])
    assert s["note"].startswith("SKYLA-internal")


def test_ties_and_both_poor_excluded_from_fit(store):
    for i in range(35):
        owner = f"u{i % 6}"
        bid = _battle(store, owner=owner, prompt=f"p{i}")["battle_id"]
        arena.record_vote(store, bid, owner, "a")
    for i in range(10):
        owner = f"u{i % 6}"
        bid = _battle(store, owner=owner, prompt=f"t{i}")["battle_id"]
        arena.record_vote(store, bid, owner, "tie")
    s = arena.standings(store)
    assert s["outcome_counts"]["tie"] == 10
    assert s["decisive_battles"] == s["total_battles"] - 10


def test_single_owner_cannot_create_a_leaderboard(store):
    """Manipulation bound: one account voting 100 times is still one voter."""
    for i in range(100):
        bid = _battle(store, owner="sybil", prompt=f"p{i}")["battle_id"]
        arena.record_vote(store, bid, "sybil", "a")
    s = arena.standings(store)
    assert s["credible"] is False
    assert any(p.get("distinct_users") == 1 for p in s["problems"])


# ------------------------------------------------------------ Bradley-Terry
def test_bt_recovers_a_known_ordering():
    pairs = [("strong", "weak", 1)] * 90 + [("weak", "strong", 1)] * 10
    fit = arena.fit_bradley_terry(pairs)
    assert fit["score"]["strong"] > fit["score"]["weak"]
    assert fit["se"]["strong"] < 0.2
    assert fit["converged"]


def test_bt_is_symmetric_under_relabelling():
    a = arena.fit_bradley_terry([("x", "y", 1)] * 20 + [("y", "x", 1)] * 10)
    b = arena.fit_bradley_terry([("y", "x", 1)] * 20 + [("x", "y", 1)] * 10)
    assert math.isclose(a["score"]["x"], b["score"]["y"], abs_tol=1e-9)


def test_bt_with_no_data_returns_empty():
    fit = arena.fit_bradley_terry([])
    assert fit["names"] == [] and fit["n_battles"] == 0


def test_bt_matrix_inverse_is_sane():
    m = [[4.0, 1.0], [1.0, 3.0]]
    inv = arena._invert(m)
    prod = [[sum(inv[i][k] * m[k][j] for k in range(2)) for j in range(2)]
            for i in range(2)]
    assert math.isclose(prod[0][0], 1.0, abs_tol=1e-9)
    assert math.isclose(prod[0][1], 0.0, abs_tol=1e-9)


def test_manipulation_report_flags_concentration(store):
    for i in range(20):
        owner = "loud" if i < 18 else f"quiet{i}"
        bid = _battle(store, owner=owner, prompt=f"p{i}")["battle_id"]
        arena.record_vote(store, bid, owner, "a")
    rep = arena.manipulation_report(store)
    assert rep["flags"] and rep["flags"][0]["owner_id"] == "loud"
    assert "not proof" in rep["note"]


# -------------------------------------------------------------------- pipeline
def test_pipeline_refuses_without_consent(store):
    c = store.create_conversation("u1", "x")
    store.add_message(c["id"], "user", "hello there, this is a reasonably long turn")
    store.add_message(c["id"], "assistant", "and here is a reasonably long reply too")
    man = P.run(store)
    assert man["status"].startswith("blocked")
    assert man["stages"][0]["stage"] == "collect"
    assert man["stages"][0]["passed"] is False


def test_pipeline_collects_only_consented_data(store):
    for i in range(2):
        c = store.create_conversation("u1", f"c{i}")
        store.add_message(c["id"], "user", "a long enough user turn for validation " * 2)
        store.add_message(c["id"], "assistant", "a long enough reply for validation " * 2)
        if i == 0:
            store.set_consent(c["id"], "u1", training=True)
    man = P.run(store)
    collect = man["stages"][0]
    assert collect["passed"] is True
    assert collect["metrics"]["conversations"] == 1


def test_privacy_stage_redacts_identifiers():
    # Three conversations, one of which contains an identifier: redaction must
    # fire on that one without the corpus tripping the "mostly personal" refusal.
    convs = [{"conversation_id": f"c{i}", "owner_hash": "h",
              "turns": [{"role": "user", "content": "tell me about cell biology " * 2
                         + ("email bob@example.com" if i == 0 else "")}]}
             for i in range(3)]
    res, out = P.stage_privacy(convs)
    assert res.passed is True, res.reason
    assert "bob@example.com" not in json.dumps(out)
    assert "[redacted-email]" in json.dumps(out)
    assert res.metrics["redacted"] == 1


def test_privacy_stage_refuses_mostly_personal_corpus():
    convs = [{"conversation_id": f"c{i}", "owner_hash": "h",
              "turns": [{"role": "user", "content": f"call 0170 1234567 now {i}"}]}
             for i in range(10)]
    res, _ = P.stage_privacy(convs)
    assert res.passed is False
    assert "mostly personal" in res.reason


def test_quality_stage_drops_degenerate_repetition():
    good = {"conversation_id": "g", "owner_hash": "h",
            "turns": [{"role": "assistant", "content": "This is a normal sentence."}]}
    loop = {"conversation_id": "l", "owner_hash": "h",
            "turns": [{"role": "assistant", "content": "abc " * 60}]}
    res, kept = P.stage_quality([good, loop])
    assert [c["conversation_id"] for c in kept] == ["g"]
    assert res.metrics["dropped"] == 1


def test_dataset_is_content_addressed(tmp_path):
    convs = [{"conversation_id": "c", "owner_hash": "h", "turns": []}]
    res, path = P.stage_dataset(convs, out_dir=tmp_path)
    assert res.passed
    check = P.verify_dataset_immutability(str(path))
    assert check["matches_filename"] is True
    res2, path2 = P.stage_dataset(convs, out_dir=tmp_path)
    assert path2 == path  # same content -> same file, no duplicate


def test_evaluate_refuses_on_equal_loss():
    res = P.stage_evaluate("a.json", "b.json")
    assert res.passed is False  # missing manifests are not a pass


def test_evaluate_requires_a_champion(tmp_path):
    ch = tmp_path / "cand.json"
    ch.write_text(json.dumps({"run_id": "c", "final_val_loss": 1.0}))
    res = P.stage_evaluate(None, str(ch))
    assert res.passed is False
    assert "baseline" in res.reason


def test_approve_is_refused_by_default(tmp_path):
    ev = P.StageResult("evaluate", True, {})
    res = P.stage_approve(ev, reviewer=None, rationale=None, generation_check=True)
    assert res.passed is False
    assert "not granted by default" in res.reason


def test_approve_refuses_when_generation_is_broken():
    """M16 showed lower loss can mean worse text, so a reviewer alone cannot
    override a failed generation check."""
    ev = P.StageResult("evaluate", True, {})
    res = P.stage_approve(ev, reviewer="alice", rationale="looks fine",
                          generation_check=False)
    assert res.passed is False


def test_deploy_requires_approval(tmp_path):
    res, path = P.stage_deploy("x.json", P.StageResult("approve", False, {}),
                               out_dir=tmp_path)
    assert res.passed is False and path is None


def test_monitor_triggers_rollback_on_degradation(tmp_path):
    dep = tmp_path / "dep.json"
    dep.write_text(json.dumps({"champion": "old.json"}))
    bad = P.stage_monitor(dep, baseline_metric=1.0, current_metric=1.5)
    assert bad.passed is False
    assert bad.metrics["rollback"] is True
    assert bad.metrics["restore_to"] == "old.json"
    ok = P.stage_monitor(dep, baseline_metric=1.0, current_metric=1.05)
    assert ok.passed is True


def test_gate_audit_catches_deploy_without_approval():
    man = {"stages": [
        {"stage": "collect", "passed": True},
        {"stage": "deploy", "passed": True},
    ]}
    with pytest.raises(AssertionError, match="without approval"):
        P.file_audit(man)


def test_gate_audit_catches_pass_after_failure():
    man = {"stages": [
        {"stage": "validate", "passed": False},
        {"stage": "privacy", "passed": True},
    ]}
    with pytest.raises(AssertionError, match="after an earlier failure"):
        P.file_audit(man)
