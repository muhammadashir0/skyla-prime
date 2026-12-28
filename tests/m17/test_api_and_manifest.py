"""M17 §5 + §6 + §11: corpus manifest integrity and the product API surface.

The API tests run against a temporary database and a temporary checkpoint so they
neither need nor mutate M14-M16 artifacts. Authentication is exercised through the
real ``/api/auth/login`` endpoint rather than by monkeypatching ``_resolve_user``,
because the point is to prove the M17 surface is behind the same gate as the rest
of the product.
"""
from __future__ import annotations

import json
import os

import pytest

# The API refuses to start without an explicit egress mode and a database path.
os.environ.setdefault("SKYLA_EGRESS_MODE", "policy")


# --------------------------------------------------------------- corpus rules
def test_manifest_partitions_are_disjoint():
    from skyla.m17.corpus_manifest import build_manifest
    man = build_manifest()
    parts = {}
    for r in man["documents"]:
        parts.setdefault(r["doc_id"], set()).add(r["partition"])
    assert all(len(v) == 1 for v in parts.values()), "a document is in two partitions"


def test_no_document_is_in_train_and_test():
    from skyla.m17.corpus_manifest import build_manifest
    man = build_manifest()
    train = {r["doc_id"] for r in man["documents"] if r["partition"] == "train"}
    test = {r["doc_id"] for r in man["documents"] if r["partition"] == "test"}
    assert train & test == set()


def test_assert_frozen_rejects_a_leak():
    """The guard must be a real check, so it is tested against both ways a
    partition can be violated."""
    from skyla.m17.corpus_manifest import assert_frozen

    # (a) a document with no partition at all
    with pytest.raises(AssertionError, match="no partition"):
        assert_frozen({"documents": [{"doc_id": "x", "partition": "unassigned"}]})

    # (b) a frozen document reachable from training
    with pytest.raises(AssertionError, match="frozen documents present"):
        assert_frozen({"documents": [{"doc_id": "x", "partition": "test"},
                                     {"doc_id": "x", "partition": "train"}]})

    # (c) a well-formed manifest passes
    assert_frozen({"documents": [{"doc_id": "a", "partition": "train"},
                                 {"doc_id": "b", "partition": "test"}]})


def test_manifest_records_every_required_field():
    from skyla.m17.corpus_manifest import build_manifest
    man = build_manifest()
    required = {"doc_id", "source_id", "licence_id", "language", "category",
                "raw_bytes", "chars", "tokens", "dup_fingerprint", "partition",
                "ingestion_date", "provenance"}
    for r in man["documents"][:5]:
        assert required <= set(r)
        assert r["raw_bytes"] > 0 and r["tokens"] > 0


def test_manifest_reports_cross_partition_duplicates():
    from skyla.m17.corpus_manifest import build_manifest
    man = build_manifest()
    assert "duplicates" in man and "cross_partition" in man["duplicates"]
    # The real corpus must be duplicate-free at the normalised level, or the
    # split is contaminated and the M16 bpb numbers are suspect.
    assert man["duplicates"]["cross_partition"] == []


def test_train_split_has_no_han_or_kana():
    """M16's headline finding: the training split is 0% CJK, so no tokenizer
    trained here can emit CJK. If this ever starts failing, M16's conclusion has
    to be revisited -- which is exactly why it is asserted."""
    from skyla.m17.corpus_manifest import build_manifest, script_profile
    man = build_manifest()
    train_docs = [r for r in man["documents"] if r["partition"] == "train"]
    han = sum(1 for r in train_docs if r["script_profile"].get("han", 0) > 0.2)
    kana = sum(1 for r in train_docs if r["script_profile"].get("kana", 0) > 0.2)
    assert han == 0 and kana == 0, (
        "training split now contains CJK documents; M16's tokenizer conclusion "
        "must be re-evaluated rather than carried forward")


def test_script_profile_classifies_known_text():
    from skyla.m17.corpus_manifest import dominant_script, script_profile
    assert dominant_script(script_profile("hello world this is English")) == "latin"
    assert dominant_script(script_profile("東京は日本の首都です")) == "han"
    assert dominant_script(script_profile("こんにちは")) == "kana"


# ------------------------------------------------------------------ API surface
@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("m17api")
    os.environ["SKYLA_M17_DB"] = str(d / "m17.sqlite")
    os.environ["SKYLA_M17_CHECKPOINT"] = str(d / "missing.json")
    from fastapi.testclient import TestClient
    from skyla.api.app import app
    return TestClient(app)


def test_m17_status_is_available(client, auth_headers):
    r = client.get("/api/m17/status", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert "state" in body
    assert body["capability_class"] == "limited-research-alpha"
    assert body["limits"]["max_concurrent_requests"] == 1


def test_all_m17_endpoints_require_auth(client):
    paths = ["/api/m17/status", "/api/m17/chats", "/api/m17/memory",
             "/api/m17/arena/standings", "/api/m17/arena/config"]
    for p in paths:
        r = client.get(p)
        assert r.status_code == 401, f"{p} was reachable without a token"


def test_chat_crud_roundtrip(client, auth_headers):
    h = auth_headers
    c = client.post("/api/m17/chat", json={"title": "Hello"}, headers=h)
    assert c.status_code == 201
    cid = c.json()["id"]

    assert client.get(f"/api/m17/chats/{cid}", headers=h).json()["messages"] == []
    assert client.patch(f"/api/m17/chats/{cid}", json={"title": "Renamed"},
                        headers=h).status_code == 200
    listed = client.get("/api/m17/chats?q=Renamed", headers=h).json()
    assert any(x["id"] == cid for x in listed["conversations"])
    assert client.delete(f"/api/m17/chats/{cid}", headers=h).status_code == 200
    assert client.get(f"/api/m17/chats/{cid}", headers=h).status_code == 404


def test_send_refuses_when_model_is_unavailable(client, auth_headers):
    """The central M17 behavioural guarantee: no silent fallback."""
    h = auth_headers
    cid = client.post("/api/m17/chat", json={"title": "t"}, headers=h).json()["id"]
    r = client.post(f"/api/m17/chats/{cid}/messages",
                    json={"content": "hello"}, headers=h)
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert detail["error"] == "model_unavailable"
    # and nothing was stored as if a model had answered
    msgs = client.get(f"/api/m17/chats/{cid}", headers=h).json()["messages"]
    assert [m["role"] for m in msgs] == []


def test_arena_refuses_battle_without_model(client, auth_headers):
    r = client.post("/api/m17/arena/battle", json={"prompt": "hi"},
                    headers=auth_headers)
    assert r.status_code == 503


def test_arena_standings_admits_it_has_no_leaderboard(client, auth_headers):
    r = client.get("/api/m17/arena/standings", headers=auth_headers)
    body = r.json()
    assert r.status_code == 200
    assert body["credible"] is False
    assert body["leaderboard"] is None


def test_consent_flags_are_separate_over_the_api(client, auth_headers):
    h = auth_headers
    cid = client.post("/api/m17/chat", json={"title": "c"}, headers=h).json()["id"]
    r = client.put(f"/api/m17/chats/{cid}/consent", json={"training": True}, headers=h)
    consent = r.json()["consent"]
    assert consent["training"] == 1
    assert consent["memory"] == 0       # untouched by the training flag
    assert consent["store"] == 1
    w = client.post(f"/api/m17/chats/{cid}/withdraw-training", headers=h)
    assert w.json()["withdrawn"] is True


def test_memory_endpoints_are_per_user(client, auth_headers, second_user_headers):
    a, b = auth_headers, second_user_headers
    client.post("/api/m17/memory", json={"text": "alice likes brevity"}, headers=a)
    client.post("/api/m17/memory", json={"text": "bob likes detail"}, headers=b)
    la = [m["text"] for m in client.get("/api/m17/memory", headers=a).json()["memories"]]
    lb = [m["text"] for m in client.get("/api/m17/memory", headers=b).json()["memories"]]
    assert la == ["alice likes brevity"]
    assert lb == ["bob likes detail"]


def test_memory_export_is_scoped(client, auth_headers):
    client.post("/api/m17/memory", json={"text": "exportable"}, headers=auth_headers)
    exp = client.get("/api/m17/memory/export", headers=auth_headers).json()
    assert exp["count"] >= 1
    assert all("bob" not in i["text"] for i in exp["items"])


def test_static_chat_ui_is_served(client):
    r = client.get("/chat/")
    assert r.status_code == 200
    assert "SKYLA" in r.text
    assert "/static/chat/app.js" in r.text


def test_chat_ui_is_responsive_and_accessible(client):
    html = client.get("/chat/").text
    assert 'name="viewport"' in html
    assert 'aria-live="polite"' in html
    assert "@media" in client.get("/static/chat/style.css").text
