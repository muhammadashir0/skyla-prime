"""M20 §9: the Arena must compare real checkpoints, blind, and refuse to rank on noise.

The previous Arena compared four decoding configurations of ONE checkpoint. These tests
pin the properties that make a checkpoint-vs-checkpoint comparison trustworthy, and
include negative controls for the ways it could quietly become a false claim.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.m17 import arena, contestants as C  # noqa: E402


# --------------------------------------------------------------- registration
def test_registry_entries_are_verified_not_trusted():
    reg = C.load_registry()
    assert reg, "registry verified nothing"
    for c in reg.values():
        assert c.parameters == 224320
        assert len(c.weights_sha256) == 64
        assert c.family == "skyla-native"
        assert c.provenance, "a contestant with no provenance cannot be audited"


def test_contestants_have_distinct_weights():
    reg = C.load_registry()
    shas = [c.weights_sha256 for c in reg.values()]
    assert len(shas) == len(set(shas)), "two contestants share weights"


def test_registering_a_missing_checkpoint_fails_loudly():
    with pytest.raises(C.ContestantError):
        C.register("ghost", "Ghost", "benchmarks/does/not/exist.json")


def test_registering_a_tampered_checkpoint_is_refused(tmp_path, monkeypatch):
    """Negative control: a header whose sha256 disagrees with the blob must be rejected."""
    d = tmp_path / "fake"
    d.mkdir()
    blob = d / "w.f64"
    blob.write_bytes(b"\x00" * 64)
    (d / "w.json").write_text(json.dumps({
        "weights_sha256": "0" * 64, "n_params": 224320, "vocab_size": 512,
        "d_model": 64, "n_layer": 3, "ctx": 128}))
    monkeypatch.setattr(C, "ROOT", tmp_path)
    # point at the header, whose sibling blob is wrong; register() resolves the blob from
    # the header's declared weights_sha256 against the file on disk
    with pytest.raises(C.ContestantError) as ei:
        C.register("x", "X", "fake/w.json")
    assert "does not match" in str(ei.value)


def test_external_baseline_cannot_be_fabricated():
    """Negative control: there is no external model here, and asking for one must fail
    rather than produce a placeholder contestant."""
    with pytest.raises(C.ContestantError):
        C.register("gpt", "GPT", "benchmarks/m17/runs/lvl4-english/final.json",
                   family="external-baseline")


def test_self_comparison_is_refused():
    with pytest.raises(C.ContestantError):
        C.assert_distinct("skyla-m19-lr016", "skyla-m19-lr016")


def test_availability_reports_the_truth():
    av = C.availability()
    assert av["n_available"] >= 1
    assert av["external_baselines"] == [], "no external baseline is available"
    assert "no external inference API" in av["external_note"]
    # every listed contestant must really be in the registry
    reg = C.load_registry()
    for e in av["available"]:
        assert e["id"] in reg


# --------------------------------------------------------------------- battles
class FakeStore:
    def __init__(self):
        self.battles = {}

    def _exec(self, sql, params=()):
        if "INSERT INTO arena_battles" in sql:
            (bid, owner, prompt, va, vb, ta, tb, mv, ts, order, tel) = params
            self.battles[bid] = dict(id=bid, owner_id=owner, prompt=prompt,
                                     variant_a=va, variant_b=vb, text_a=ta, text_b=tb,
                                     model_version=mv, created_at=ts, shown_order=order,
                                     telemetry=tel, voted_at=None, outcome=None,
                                     reason=None)
        elif "UPDATE arena_battles" in sql:
            ts, outcome, reason, bid, owner = params
            self.battles[bid].update(voted_at=ts, outcome=outcome, reason=reason)

    def _one(self, sql, params=()):
        bid, owner = params
        b = self.battles.get(bid)
        return b if b and b["owner_id"] == owner else None

    def _rows(self, sql, params=()):
        return [b for b in self.battles.values() if b["voted_at"] is not None]


class FakeEngine:
    def __init__(self, tag):
        self.tag, self.ready = tag, True
        self.checkpoint = tag

    def load(self):
        return {"loaded": True}


class FakeRec:
    def __init__(self, n):
        self.generated_tokens, self.stop_reason = n, "max_tokens"


def _factory_for(reg, texts):
    def mk(checkpoint):
        cid = next(c.id for c in reg.values() if c.checkpoint == checkpoint)
        return FakeEngine(texts.get(cid, "text"))
    return mk


def test_battle_withholds_identities_until_vote():
    reg = C.load_registry()
    ids = list(reg)[:2]
    st = FakeStore()
    texts = {ids[0]: "first answer", ids[1]: "second answer"}
    # engine factory returns objects with a real .generate
    def mk(cp):
        cid = next(c.id for c in reg.values() if c.checkpoint == cp)
        e = FakeEngine(cp)
        e.generate = lambda prompt, cfg: (texts[cid], FakeRec(7))
        return e
    b = arena.create_battle_models(st, "owner", "prompt", ids[0], ids[1],
                                   engine_factory=mk, shuffle_seed=7)
    blob = json.dumps({"A": b["sides"]["A"], "B": b["sides"]["B"]})
    for cid, c in reg.items():
        if cid in ids:
            assert c.label not in blob, f"identity {c.label!r} leaked before the vote"
            assert c.weights_sha256[:12] not in blob
    assert b["hidden_until_vote"] is True
    assert b["comparison_kind"] == "checkpoints"

    v = arena.record_vote_models(st, b["battle_id"], "owner", "a")
    assert set(v["reveals_identities"]) == {"A", "B"}
    assert all(v["reveals_identities"][k] for k in ("A", "B"))


def test_double_vote_is_refused():
    reg = C.load_registry()
    ids = list(reg)[:2]
    st = FakeStore()

    def mk(cp):
        e = FakeEngine(cp)
        e.generate = lambda prompt, cfg: ("some text", FakeRec(5))
        return e
    b = arena.create_battle_models(st, "o", "p", ids[0], ids[1], engine_factory=mk,
                                   shuffle_seed=1)
    arena.record_vote_models(st, b["battle_id"], "o", "b")
    with pytest.raises(ValueError):
        arena.record_vote_models(st, b["battle_id"], "o", "a")


def test_vote_from_another_owner_is_not_found():
    """Tenant isolation: a battle belongs to its owner."""
    reg = C.load_registry()
    ids = list(reg)[:2]
    st = FakeStore()

    def mk(cp):
        e = FakeEngine(cp)
        e.generate = lambda prompt, cfg: ("t", FakeRec(3))
        return e
    b = arena.create_battle_models(st, "alice", "p", ids[0], ids[1],
                                   engine_factory=mk, shuffle_seed=2)
    with pytest.raises(KeyError):
        arena.record_vote_models(st, b["battle_id"], "bob", "a")


def test_empty_response_refuses_the_battle():
    """A blank side would be shown as a candidate the user cannot judge."""
    reg = C.load_registry()
    ids = list(reg)[:2]
    st = FakeStore()

    def mk(cp):
        e = FakeEngine(cp)
        e.generate = lambda prompt, cfg: ("   ", FakeRec(0))
        return e
    with pytest.raises(arena.InsufficientCandidates):
        arena.create_battle_models(st, "o", "p", ids[0], ids[1], engine_factory=mk,
                                   shuffle_seed=3)


def test_invalid_outcome_is_rejected():
    reg = C.load_registry()
    ids = list(reg)[:2]
    st = FakeStore()

    def mk(cp):
        e = FakeEngine(cp)
        e.generate = lambda prompt, cfg: ("t", FakeRec(3))
        return e
    b = arena.create_battle_models(st, "o", "p", ids[0], ids[1], engine_factory=mk,
                                   shuffle_seed=4)
    for bad in ("c", "winner", "", "A "):
        with pytest.raises(ValueError):
            arena.record_vote_models(st, b["battle_id"], "o", bad)


# ------------------------------------------------------------ ranking integrity
def test_no_leaderboard_on_insufficient_data():
    """One vote must never produce a ranking."""
    reg = C.load_registry()
    ids = list(reg)[:2]
    rows = [{"owner_id": "u1", "variant_a": ids[0], "variant_b": ids[1],
             "outcome": "a", "prompt": "p",
             "telemetry": json.dumps({"kind": "checkpoints"}), "voted_at": 1.0}]
    st = arena._standings_from_rows(rows)
    assert st["credible"] is False
    assert "ranking" not in st
    assert st["leaderboard"] is None
    assert st["reason"]


def test_one_user_cannot_satisfy_the_distinct_user_floor():
    """Ten votes from one account must not make a pair credible."""
    reg = C.load_registry()
    ids = list(reg)[:2]
    rows = [{"owner_id": "sock", "variant_a": ids[0], "variant_b": ids[1],
             "outcome": "a", "prompt": "p",
             "telemetry": json.dumps({"kind": "checkpoints"}),
             "voted_at": float(i)} for i in range(30)]
    st = arena._standings_from_rows(rows)
    assert st["credible"] is False, "a single account produced a credible leaderboard"


def test_sufficient_distinct_users_produces_a_ranking():
    """Positive control: the ranking machinery must work when the data supports it."""
    reg = C.load_registry()
    ids = list(reg)[:2]
    rows = []
    # The floor is arena.MIN_BATTLES_PER_PAIR battles across arena.MIN_DISTINCT_USERS
    # distinct users. Supply exactly enough to clear it, then check the ranking reflects
    # the 26-4 majority rather than collapsing to a coin flip.
    n = arena.MIN_BATTLES_PER_PAIR
    users = arena.MIN_DISTINCT_USERS
    for i in range(max(n, users)):
        first_wins = i < int(max(n, users) * 0.87)
        win = ids[0] if first_wins else ids[1]
        lose = ids[1] if first_wins else ids[0]
        rows.append({"owner_id": f"user{i % users}", "variant_a": win, "variant_b": lose,
                     "outcome": "a", "prompt": f"p{i}",
                     "telemetry": json.dumps({"kind": "checkpoints"}),
                     "voted_at": float(i)})
    st = arena._standings_from_rows(rows)
    assert st["credible"] is True
    assert st["ranking"][0]["contestant"] == ids[0]
    assert st["ranking"][0]["score"] > st["ranking"][1]["score"]


def test_config_and_checkpoint_rankings_never_mix():
    """A config battle must not appear in the checkpoint leaderboard."""
    reg = C.load_registry()
    ids = list(reg)[:2]
    st = FakeStore()
    # one checkpoint battle, one config battle
    st._exec("INSERT INTO arena_battles VALUES (?,?,?,?,?,?,?,?,?,?,?)",
             ("b1", "u1", "p", ids[0], ids[1], "x", "y", "m", 1.0, "ab",
              json.dumps({"kind": "checkpoints"})))
    st._exec("INSERT INTO arena_battles VALUES (?,?,?,?,?,?,?,?,?,?,?)",
             ("b2", "u2", "p", "cfg-greedy", "cfg-sampled", "x", "y", "m", 2.0, "ab",
              json.dumps({"kind": "configs"})))
    for b in st.battles.values():
        b["voted_at"] = 1.0
        b["outcome"] = "a"
    ck = arena.standings_by_kind(st, "checkpoints")
    cf = arena.standings_by_kind(st, "configs")
    assert ck["battles"] == 1 and cf["battles"] == 1
    names_ck = {r["contestant"] for r in (ck.get("ranking") or [])}
    assert "cfg-greedy" not in names_ck
