"""M17 §7: the three permissions must stay separate, and memory must be isolated.

These tests are written as attacks, not as smoke tests. Each one tries to make the
product treat one permission as another: storing a conversation as consent to
train, a vote as a weight change, or one user's memory as another's context.
"""
from __future__ import annotations

import pytest

from skyla.m17.store import Store


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "m17.sqlite")
    yield s
    s.close()


def _conv_with_turns(store, owner="u1", turns=None):
    c = store.create_conversation(owner, "Test")
    for role, text in (turns or [("user", "Hello there"),
                                 ("assistant", "A perfectly ordinary reply.")]):
        store.add_message(c["id"], role, text)
    return c["id"]


# ---------------------------------------------------------- permission plumbing
def test_storing_a_conversation_is_not_training_consent(store):
    """The single most important privacy invariant in M17: using the product must
    not enrol the user in training."""
    cid = _conv_with_turns(store)
    consent = store.get_consent(cid)
    assert consent["store"] == 1
    assert consent["training"] == 0
    assert store.training_eligible(cid) is False
    assert store.training_corpus() == []


def test_training_requires_explicit_opt_in_and_appears_in_corpus(store):
    cid = _conv_with_turns(store)
    store.set_consent(cid, "u1", training=True)
    assert store.training_eligible(cid) is True
    corpus = store.training_corpus()
    assert len(corpus) == 1
    assert corpus[0]["dataset_snapshot"].startswith("m17-snapshot-")


def test_permissions_are_independent(store):
    cid = _conv_with_turns(store)
    store.set_consent(cid, "u1", memory=True)
    c = store.get_consent(cid)
    assert c["memory"] == 1 and c["training"] == 0 and c["store"] == 1
    store.set_consent(cid, "u1", training=True)
    c = store.get_consent(cid)
    assert c["training"] == 1 and c["memory"] == 1
    store.set_consent(cid, "u1", store=False)
    c = store.get_consent(cid)
    assert c["store"] == 0 and c["training"] == 1


def test_product_is_usable_with_training_off(store):
    """M17 requires usability with participation off: every non-training action
    must work without the training flag."""
    cid = _conv_with_turns(store)
    assert store.get_consent(cid)["training"] == 0
    assert store.list_messages(cid)
    assert store.rename_conversation(cid, "u1", "Renamed")
    assert store.add_memory("u1", "prefers short answers")["id"]
    assert store.add_feedback(store.list_messages(cid)[0]["id"], "u1", "up")


def test_unknown_consent_flag_is_rejected(store):
    cid = _conv_with_turns(store)
    with pytest.raises(ValueError, match="unknown consent flags"):
        store.set_consent(cid, "u1", train=True)  # typo must not be ignored


def test_training_corpus_excludes_withdrawn(store):
    cid = _conv_with_turns(store)
    store.set_consent(cid, "u1", training=True)
    assert len(store.training_corpus()) == 1
    out = store.withdraw_training(cid, "u1")
    assert out["withdrawn"] is True
    assert store.training_eligible(cid) is False
    assert store.training_corpus() == []


def test_withdrawal_reports_what_it_cannot_undo(store):
    """A withdrawal that silently claims to remove already-frozen data would be a
    false promise. It must name the snapshot instead."""
    cid = _conv_with_turns(store)
    store.set_consent(cid, "u1", training=True)
    snapshot = store.training_corpus()[0]["dataset_snapshot"]
    out = store.withdraw_training(cid, "u1")
    assert snapshot in out["already_frozen_into"]
    assert "not claimed here" in out["note"]


def test_deleting_a_conversation_removes_its_training_contribution(store):
    cid = _conv_with_turns(store)
    store.set_consent(cid, "u1", training=True)
    assert store.delete_conversation(cid, "u1")
    assert store.training_eligible(cid) is False
    rows = store._rows("SELECT * FROM training_contributions WHERE conversation_id=?",
                       (cid,))
    assert rows and all(r["withdrawn_at"] for r in rows)


# ------------------------------------------------------------------- isolation
def test_memory_is_per_user(store):
    store.add_memory("u1", "u1 secret preference")
    store.add_memory("u2", "u2 secret preference")
    u1 = [m["text"] for m in store.list_memory("u1")]
    u2 = [m["text"] for m in store.list_memory("u2")]
    assert u1 == ["u1 secret preference"]
    assert u2 == ["u2 secret preference"]


def test_cannot_edit_or_delete_another_users_memory(store):
    mid = store.add_memory("u1", "private")["id"]
    assert store.update_memory(mid, "u2", text="hijacked") is False
    assert store.delete_memory(mid, "u2") is False
    assert store.list_memory("u1")[0]["text"] == "private"


def test_cannot_read_another_users_conversation(store):
    cid = _conv_with_turns(store, owner="u1")
    assert store.get_conversation(cid, "u2") is None
    assert store.rename_conversation(cid, "u2", "x") is False
    assert store.delete_conversation(cid, "u2") is False
    assert store.list_conversations("u2") == []


def test_memory_is_only_used_when_relevant(store):
    store.add_memory("u1", "The user is allergic to peanuts")
    store.add_memory("u1", "The user prefers python for scripting")
    used = store.relevant_memory("u1", "Which language should I use for scripting?")
    texts = [m["text"] for m in used]
    assert any("python" in t for t in texts)
    assert not any("peanut" in t for t in texts)


def test_memory_with_no_shared_terms_returns_nothing(store):
    store.add_memory("u1", "The user has a dog called Rex")
    assert store.relevant_memory("u1", "explain eigenvalues") == []


def test_disabled_memory_is_not_used(store):
    mid = store.add_memory("u1", "The user likes verbose explanations")["id"]
    store.update_memory(mid, "u1", enabled=False)
    assert store.relevant_memory("u1", "verbose explanations please") == []
    assert store.list_memory("u1", include_disabled=False) == []


def test_memory_export_and_purge(store):
    store.add_memory("u1", "one")
    store.add_memory("u1", "two")
    store.add_memory("u2", "other user")
    exp = store.export_memory("u1")
    assert len(exp["items"]) == 2
    assert all("other user" not in i["text"] for i in exp["items"])
    assert store.purge_memory("u1") == 2
    assert store.list_memory("u1") == []
    assert len(store.list_memory("u2")) == 1


# ------------------------------------------------------------ chat bookkeeping
def test_edit_preserves_the_original_record(store):
    cid = _conv_with_turns(store)
    msg = store.list_messages(cid)[0]
    store.edit_message(msg["id"], "u1", "Hello there, edited")
    visible = store.list_messages(cid)
    assert visible[0]["content"] == "Hello there, edited"
    assert visible[0]["edited_from"] == msg["id"]


def test_truncate_after_drops_the_following_branch(store):
    cid = _conv_with_turns(store, turns=[("user", "q1"), ("assistant", "a1"),
                                         ("user", "q2"), ("assistant", "a2")])
    msgs = store.list_messages(cid)
    store.truncate_after(cid, "u1", msgs[2]["id"])
    remaining = [m["content"] for m in store.list_messages(cid)]
    assert remaining == ["q1", "a1"]


def test_cannot_truncate_another_users_conversation(store):
    cid = _conv_with_turns(store, owner="u1")
    assert store.truncate_after(cid, "u2", store.list_messages(cid)[0]["id"]) == 0


def test_search_finds_conversations_by_message_content(store):
    cid = _conv_with_turns(store, turns=[("user", "tell me about mitochondria")])
    assert store.list_conversations("u1", "mitochondria")[0]["id"] == cid
    assert store.list_conversations("u1", "nonexistent-term") == []


def test_feedback_requires_a_valid_rating(store):
    cid = _conv_with_turns(store)
    mid = store.list_messages(cid)[0]["id"]
    with pytest.raises(ValueError):
        store.add_feedback(mid, "u1", "maybe")
    store.add_feedback(mid, "u1", "up")
    assert store.feedback_summary("u1") == {"up": 1, "down": 0}


def test_database_file_is_not_world_readable(store):
    import os
    import stat
    mode = stat.S_IMODE(os.stat(store.path).st_mode)
    assert mode & 0o077 == 0, f"permissions {oct(mode)} leak to other users"
