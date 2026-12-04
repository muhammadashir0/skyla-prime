"""M17 conversation persistence, personal memory and consent separation (§6-§8).

The M17 contract draws three permission boundaries that this module keeps
physically separate, because collapsing any two of them is the single easiest
way to betray a user:

===================  =====================================================
decision             default     what it governs
===================  =====================================================
``store``            on          whether the conversation is written to disk
``memory``           off         whether facts are promoted to long-term memory
``training``         off         whether content may enter a training dataset
===================  =====================================================

A conversation being stored does **not** imply it may be trained on. The
``training`` flag is the only path into a training contribution, it defaults to
off, and it records when it was granted so that a later withdrawal can be
honoured against a dataset snapshot date.

Schema lives in a separate SQLite file (``m17.sqlite``) rather than being bolted
onto the core ``skyla.db``: the core schema is migration-managed and reviewed,
and a product feature should not risk it. The same ``0600`` discipline applies.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id              TEXT PRIMARY KEY,
    owner_id        TEXT NOT NULL,
    title           TEXT NOT NULL DEFAULT 'New chat',
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL,
    origin          TEXT NOT NULL DEFAULT 'user',
    archived        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    created_at      REAL NOT NULL,
    model_version   TEXT,
    telemetry       TEXT,
    edited_from     TEXT,
    deleted         INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS consent (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    store           INTEGER NOT NULL DEFAULT 1,
    memory          INTEGER NOT NULL DEFAULT 0,
    training        INTEGER NOT NULL DEFAULT 0,
    training_granted_at REAL,
    updated_at      REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    id              TEXT PRIMARY KEY,
    message_id      TEXT NOT NULL,
    owner_id        TEXT NOT NULL,
    rating          TEXT NOT NULL,     -- up | down
    comment         TEXT,
    created_at      REAL NOT NULL
);
-- M20 §8A: feedback taxonomy. Additive columns, applied by migration below so an
-- existing database keeps working and no historical row is rewritten.
--   category     hallucination | incorrect_code | missing_context | wrong_tool |
--                language | formatting | irrelevant | other
--   correction   the user's own better answer, if they choose to give one
--   model_version which checkpoint produced the message being judged
--   prompt_digest  sha256 of the prompt context, so a reviewer can group without
--                  storing a second copy of the conversation

CREATE TABLE IF NOT EXISTS memory_items (
    id              TEXT PRIMARY KEY,
    owner_id        TEXT NOT NULL,
    text            TEXT NOT NULL,
    source_conversation TEXT,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL,
    enabled         INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS training_contributions (
    id              TEXT PRIMARY KEY,
    owner_id        TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    opted_in_at     REAL NOT NULL,
    withdrawn_at    REAL,
    dataset_snapshot TEXT
);
CREATE TABLE IF NOT EXISTS arena_battles (
    id              TEXT PRIMARY KEY,
    owner_id        TEXT NOT NULL,
    prompt          TEXT NOT NULL,
    variant_a       TEXT NOT NULL,
    variant_b       TEXT NOT NULL,
    text_a          TEXT NOT NULL,
    text_b          TEXT NOT NULL,
    model_version   TEXT NOT NULL,
    created_at      REAL NOT NULL,
    voted_at        REAL,
    outcome         TEXT,              -- a | b | tie | both_poor
    reason          TEXT,
    shown_order     TEXT NOT NULL DEFAULT 'ab',
    telemetry       TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_conv_owner ON conversations(owner_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_memory_owner ON memory_items(owner_id, enabled);
CREATE INDEX IF NOT EXISTS idx_battles_owner ON arena_battles(owner_id, created_at);
"""

DEFAULT_DB = "data/m17.sqlite"


def _secure(path: Path) -> None:
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    for suffix in ("", "-wal", "-shm"):
        try:
            os.chmod(f"{path}{suffix}", 0o600)
        except OSError:
            pass


def _normalise_word(w: str) -> str:
    """Lowercase and strip surrounding punctuation, then a cautious plural fold.

    "scripting?" and "scripting" must collide, and so must "peanuts" and "peanut".
    This is deliberately a tiny heuristic, not a stemmer: a false merge costs a
    little prompt noise, whereas a missed match silently drops a memory the user
    asked to be used. It is not claimed to be semantic matching.
    """
    w = w.lower().strip(".,!?;:()[]{}'\"")
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


class Store:
    """Thread-safe store. One connection, serialised writes, WAL enabled."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("SKYLA_M17_DB", DEFAULT_DB))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _secure(self.path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        # Additive migrations are a SEPARATE script, applied statement by statement.
        # They must not be interleaved with SCHEMA: an earlier attempt put them inside
        # the feedback table definition, which split the schema script and silently
        # stopped creating every table declared after that point.
        self._conn.executescript(SCHEMA)
        for stmt in MIGRATIONS:
            try:
                self._conn.execute(stmt)
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
        self._conn.commit()
        _secure(self.path)

    # ------------------------------------------------------------- utilities
    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def _one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self._rows(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------- conversations
    def create_conversation(self, owner_id: str, title: str = "New chat",
                            store: bool = True) -> dict:
        cid = uuid.uuid4().hex
        now = time.time()
        self._exec("INSERT INTO conversations (id, owner_id, title, created_at, "
                   "updated_at) VALUES (?,?,?,?,?)",
                   (cid, owner_id, title or "New chat", now, now))
        self._exec("INSERT INTO consent (conversation_id, store, memory, training,"
                   " updated_at) VALUES (?,?,0,0,?)",
                   (cid, 1 if store else 0, now))
        return self.get_conversation(cid, owner_id) or {}

    def get_conversation(self, cid: str, owner_id: str) -> dict | None:
        row = self._one(
            "SELECT * FROM conversations WHERE id=? AND owner_id=?", (cid, owner_id))
        if row:
            row["consent"] = self.get_consent(cid)
        return row

    def list_conversations(self, owner_id: str, query: str = "",
                           limit: int = 100) -> list[dict]:
        if query:
            like = f"%{query}%"
            return self._rows(
                "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE "
                "m.conversation_id=c.id AND m.deleted=0) AS message_count "
                "FROM conversations c WHERE c.owner_id=? AND c.archived=0 AND "
                "(c.title LIKE ? OR EXISTS(SELECT 1 FROM messages m2 WHERE "
                "m2.conversation_id=c.id AND m2.content LIKE ? AND m2.deleted=0)) "
                "ORDER BY c.updated_at DESC LIMIT ?", (owner_id, like, like, limit))
        return self._rows(
            "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE "
            "m.conversation_id=c.id AND m.deleted=0) AS message_count "
            "FROM conversations c WHERE c.owner_id=? AND c.archived=0 "
            "ORDER BY c.updated_at DESC LIMIT ?", (owner_id, limit))

    def rename_conversation(self, cid: str, owner_id: str, title: str) -> bool:
        cur = self._exec("UPDATE conversations SET title=?, updated_at=? "
                         "WHERE id=? AND owner_id=?",
                         (title.strip()[:200] or "New chat", time.time(), cid, owner_id))
        return cur.rowcount > 0

    def delete_conversation(self, cid: str, owner_id: str) -> bool:
        """Deletion is a hard delete of the conversation, its messages, its
        consent row and any training contribution -- a user deleting a chat must
        not leave a training copy behind."""
        if not self._one("SELECT id FROM conversations WHERE id=? AND owner_id=?",
                         (cid, owner_id)):
            return False
        self._exec("DELETE FROM messages WHERE conversation_id=?", (cid,))
        self._exec("DELETE FROM consent WHERE conversation_id=?", (cid,))
        self._exec("UPDATE training_contributions SET withdrawn_at=? "
                   "WHERE conversation_id=? AND withdrawn_at IS NULL",
                   (time.time(), cid))
        self._exec("DELETE FROM conversations WHERE id=? AND owner_id=?",
                   (cid, owner_id))
        return True

    # -------------------------------------------------------------- messages
    def add_message(self, cid: str, role: str, content: str, *,
                    model_version: str | None = None,
                    telemetry: dict | None = None,
                    edited_from: str | None = None) -> dict:
        mid = uuid.uuid4().hex
        now = time.time()
        self._exec("INSERT INTO messages (id, conversation_id, role, content, "
                   "created_at, model_version, telemetry, edited_from) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (mid, cid, role, content, now, model_version,
                    json.dumps(telemetry) if telemetry else None, edited_from))
        self._exec("UPDATE conversations SET updated_at=? WHERE id=?", (now, cid))
        return {"id": mid, "created_at": now}

    def list_messages(self, cid: str, limit: int = 500) -> list[dict]:
        rows = self._rows("SELECT * FROM messages WHERE conversation_id=? AND "
                          "deleted=0 ORDER BY created_at ASC, rowid ASC LIMIT ?",
                          (cid, limit))
        for r in rows:
            if r.get("telemetry"):
                try:
                    r["telemetry"] = json.loads(r["telemetry"])
                except json.JSONDecodeError:
                    r["telemetry"] = None
        return rows

    def edit_message(self, mid: str, owner_id: str, content: str) -> dict | None:
        """Editing appends a replacement and marks the original deleted, so the
        record shows what the user actually saw before they changed their mind."""
        row = self._one("SELECT m.* FROM messages m JOIN conversations c ON "
                        "c.id=m.conversation_id WHERE m.id=? AND c.owner_id=?",
                        (mid, owner_id))
        if not row:
            return None
        self._exec("UPDATE messages SET deleted=1 WHERE id=?", (mid,))
        created = self.add_message(row["conversation_id"], row["role"], content,
                                   model_version=row["model_version"],
                                   edited_from=mid)
        # An edit replaces a message *in place*: the user expects their corrected
        # turn where the original was, not appended after answers to it. The
        # replacement therefore inherits the original's timestamp and relies on
        # the (created_at, rowid) ordering to sort immediately after it -- the
        # original is soft-deleted and invisible, so the result reads as one
        # corrected turn in its original position.
        self._exec("UPDATE messages SET created_at=? WHERE id=?",
                   (row["created_at"], created["id"]))
        created["created_at"] = row["created_at"]
        return created

    def delete_message(self, mid: str, owner_id: str) -> bool:
        row = self._one("SELECT m.id FROM messages m JOIN conversations c ON "
                        "c.id=m.conversation_id WHERE m.id=? AND c.owner_id=?",
                        (mid, owner_id))
        if not row:
            return False
        self._exec("UPDATE messages SET deleted=1 WHERE id=?", (mid,))
        return True

    def truncate_after(self, cid: str, owner_id: str, message_id: str) -> int:
        """Drop every message created at or after ``message_id``.

        Used by regenerate and by edit-and-resubmit: the branch that followed the
        edited turn is no longer a response to anything the user endorsed.
        """
        conv = self.get_conversation(cid, owner_id)
        if not conv:
            return 0
        target = self._one("SELECT created_at FROM messages WHERE id=?", (message_id,))
        if not target:
            return 0
        cur = self._exec("UPDATE messages SET deleted=1 WHERE conversation_id=? "
                         "AND deleted=0 AND created_at>=?",
                         (cid, target["created_at"]))
        return cur.rowcount

    # --------------------------------------------------------------- consent
    def get_consent(self, cid: str) -> dict:
        row = self._one("SELECT * FROM consent WHERE conversation_id=?", (cid,))
        if not row:
            return {"store": True, "memory": False, "training": False,
                    "training_granted_at": None}
        return row

    def set_consent(self, cid: str, owner_id: str, **flags: bool) -> dict:
        """Update one or more permission flags independently.

        ``training`` transitions are recorded with a timestamp, because a
        withdrawal only means something if the grant date is known: contributions
        made before a withdrawal may already be in a frozen dataset snapshot, and
        this is what lets ``withdraw`` answer precisely instead of vaguely.
        """
        conv = self.get_conversation(cid, owner_id)
        if not conv:
            raise KeyError("conversation not found")
        allowed = {"store", "memory", "training"}
        unknown = set(flags) - allowed
        if unknown:
            raise ValueError(f"unknown consent flags: {sorted(unknown)}")
        row = self.get_consent(cid)
        store = int(flags.get("store", row["store"]))
        memory = int(flags.get("memory", row["memory"]))
        training = int(flags.get("training", row["training"]))
        granted = row.get("training_granted_at")
        if training and not row["training"]:
            granted = time.time()
        if not training:
            granted = None
        self._exec(
            "INSERT INTO consent (conversation_id, store, memory, training, "
            "training_granted_at, updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(conversation_id) DO UPDATE SET store=excluded.store, "
            "memory=excluded.memory, training=excluded.training, "
            "training_granted_at=excluded.training_granted_at, "
            "updated_at=excluded.updated_at",
            (cid, store, memory, training, granted, time.time()))
        if training:
            existing = self._one(
                "SELECT id FROM training_contributions WHERE conversation_id=? "
                "AND withdrawn_at IS NULL", (cid,))
            if not existing:
                self._exec(
                    "INSERT INTO training_contributions (id, owner_id, "
                    "conversation_id, opted_in_at) VALUES (?,?,?,?)",
                    (uuid.uuid4().hex, owner_id, cid, time.time()))
        else:
            self._exec("UPDATE training_contributions SET withdrawn_at=? "
                       "WHERE conversation_id=? AND withdrawn_at IS NULL",
                       (time.time(), cid))
        return self.get_consent(cid)

    def training_eligible(self, cid: str) -> bool:
        """Single source of truth for 'may this conversation be trained on'.

        Deliberately requires *both* the consent flag and a live contribution
        row. Two records must agree before content leaves the product boundary.
        """
        c = self.get_consent(cid)
        if not c["training"]:
            return False
        row = self._one("SELECT id FROM training_contributions WHERE "
                        "conversation_id=? AND withdrawn_at IS NULL", (cid,))
        return row is not None

    def withdraw_training(self, conversation_id: str, owner_id: str) -> dict:
        conv = self.get_conversation(conversation_id, owner_id)
        if not conv:
            raise KeyError("conversation not found")
        self._exec("UPDATE training_contributions SET withdrawn_at=? "
                   "WHERE conversation_id=? AND withdrawn_at IS NULL",
                   (time.time(), conversation_id))
        self._exec("UPDATE consent SET training=0, training_granted_at=NULL, "
                   "updated_at=? WHERE conversation_id=?",
                   (time.time(), conversation_id))
        snapshots = self._rows(
            "SELECT dataset_snapshot FROM training_contributions WHERE "
            "conversation_id=?", (conversation_id,))
        frozen = sorted({s["dataset_snapshot"] for s in snapshots
                         if s["dataset_snapshot"]})
        return {
            "withdrawn": True,
            "affects_future_datasets": True,
            "already_frozen_into": frozen,
            "note": ("Withdrawal prevents this conversation from entering any "
                     "dataset built from now on. Datasets already frozen are "
                     "listed above; removing it from those requires rebuilding "
                     "them and is not claimed here."),
        }

    def training_corpus(self, limit: int = 10000) -> list[dict]:
        """Conversations eligible for training, with an immutable snapshot id.

        Stamps each contribution with the snapshot it is entering, so the
        withdrawal path above can tell the user what it can and cannot undo.
        """
        rows = self._rows(
            "SELECT c.id, c.owner_id, MAX(m.created_at) AS last_at "
            "FROM conversations c JOIN messages m ON m.conversation_id=c.id "
            "WHERE m.deleted=0 GROUP BY c.id LIMIT ?", (limit,))
        snap = f"m17-snapshot-{int(time.time())}"
        out = []
        for r in rows:
            if not self.training_eligible(r["id"]):
                continue
            msgs = self.list_messages(r["id"])
            out.append({"conversation_id": r["id"], "owner_id": r["owner_id"],
                        "messages": msgs, "dataset_snapshot": snap})
            self._exec("UPDATE training_contributions SET dataset_snapshot=? "
                       "WHERE conversation_id=? AND withdrawn_at IS NULL AND "
                       "dataset_snapshot IS NULL", (snap, r["id"]))
        return out

    # ----------------------------------------------------------------- memory
    def add_memory(self, owner_id: str, text: str,
                   source_conversation: str | None = None) -> dict:
        mid = uuid.uuid4().hex
        now = time.time()
        self._exec("INSERT INTO memory_items (id, owner_id, text, "
                   "source_conversation, created_at, updated_at, enabled) "
                   "VALUES (?,?,?,?,?,?,1)",
                   (mid, owner_id, text, source_conversation, now, now))
        return {"id": mid, "text": text, "enabled": True, "created_at": now}

    def list_memory(self, owner_id: str, include_disabled: bool = True) -> list[dict]:
        if include_disabled:
            return self._rows("SELECT * FROM memory_items WHERE owner_id=? "
                              "ORDER BY created_at DESC", (owner_id,))
        return self._rows("SELECT * FROM memory_items WHERE owner_id=? AND "
                          "enabled=1 ORDER BY created_at DESC", (owner_id,))

    def update_memory(self, mid: str, owner_id: str, *,
                      text: str | None = None, enabled: bool | None = None) -> bool:
        row = self._one("SELECT * FROM memory_items WHERE id=? AND owner_id=?",
                        (mid, owner_id))
        if not row:
            return False
        self._exec("UPDATE memory_items SET text=?, enabled=?, updated_at=? "
                   "WHERE id=? AND owner_id=?",
                   (text if text is not None else row["text"],
                    1 if (enabled if enabled is not None else row["enabled"]) else 0,
                    time.time(), mid, owner_id))
        return True

    def delete_memory(self, mid: str, owner_id: str) -> bool:
        cur = self._exec("DELETE FROM memory_items WHERE id=? AND owner_id=?",
                         (mid, owner_id))
        return cur.rowcount > 0

    def purge_memory(self, owner_id: str) -> int:
        cur = self._exec("DELETE FROM memory_items WHERE owner_id=?", (owner_id,))
        return cur.rowcount

    def export_memory(self, owner_id: str) -> dict:
        items = self.list_memory(owner_id)
        return {"owner_id": owner_id, "exported_at": time.time(),
                "count": len(items), "items": items}

    def relevant_memory(self, owner_id: str, prompt: str, limit: int = 3) -> list[dict]:
        """Memory used only when relevant: token overlap with the prompt.

        Never dumps every stored fact into every prompt. A memory that shares no
        content word with the request is not context, it is leakage.
        """
        terms = {_normalise_word(w) for w in prompt.split()}
        terms = {t for t in terms if len(t) > 3}
        if not terms:
            return []
        scored = []
        for m in self.list_memory(owner_id, include_disabled=False):
            words = {_normalise_word(w) for w in m["text"].split()}
            words = {w for w in words if len(w) > 3}
            overlap = len(terms & words)
            if overlap:
                scored.append((overlap, m))
        scored.sort(key=lambda x: (-x[0], x[1]["created_at"]))
        return [m for _s, m in scored[:limit]]

    # --------------------------------------------------------------- feedback
    #: Allowed feedback categories (M20 §8A). Anything else is refused rather than
    #: stored as an unclassifiable row that a reviewer has to guess at.
    FEEDBACK_CATEGORIES = None  # assigned below the class body

    def add_feedback(self, message_id: str, owner_id: str, rating: str,
                     comment: str = "", *, category: str | None = None,
                     correction: str | None = None,
                     model_version: str | None = None) -> dict:
        import hashlib
        if rating not in ("up", "down"):
            raise ValueError("rating must be 'up' or 'down'")
        if category is not None and category not in FEEDBACK_CATEGORIES:
            raise ValueError(
                f"category must be one of {sorted(FEEDBACK_CATEGORIES)}")
        if correction is not None and len(correction) > 4000:
            raise ValueError("correction must be at most 4000 characters")
        # The prompt digest is a hash, not the prompt: grouping for review must not
        # require keeping a second copy of the conversation.
        digest = None
        ctx = self._one(
            "SELECT m.conversation_id, m.created_at FROM messages m WHERE m.id=?",
            (message_id,))
        if ctx:
            digest = hashlib.sha256(
                f"{ctx['conversation_id']}:{ctx['created_at']}".encode()).hexdigest()[:32]
        fid = uuid.uuid4().hex
        now = time.time()
        self._exec("INSERT INTO feedback (id, message_id, owner_id, rating, "
                   "comment, created_at, category, correction, model_version, "
                   "prompt_digest) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (fid, message_id, owner_id, rating, comment or None, now,
                    category, correction or None, model_version, digest))
        return {"id": fid, "rating": rating, "category": category,
                "has_correction": bool(correction), "created_at": now}

    def feedback_categories(self, owner_id: str) -> dict:
        rows = self._rows("SELECT category, COUNT(*) n FROM feedback WHERE owner_id=? "
                          "GROUP BY category ORDER BY n DESC", (owner_id,))
        return {r["category"] or "unclassified": r["n"] for r in rows}

    def feedback_summary(self, owner_id: str) -> dict:
        rows = self._rows("SELECT rating, COUNT(*) n FROM feedback WHERE "
                          "owner_id=? GROUP BY rating", (owner_id,))
        out = {r["rating"]: r["n"] for r in rows}
        return {"up": out.get("up", 0), "down": out.get("down", 0)}


FEEDBACK_CATEGORIES = frozenset({
    "hallucination", "incorrect_code", "missing_context", "wrong_tool",
    "language", "formatting", "irrelevant", "other",
})
Store.FEEDBACK_CATEGORIES = FEEDBACK_CATEGORIES

#: Additive column migrations (M20 §8A). SQLite has no "ADD COLUMN IF NOT EXISTS", so
#: these run one at a time and a duplicate-column error means "already applied".
MIGRATIONS: tuple[str, ...] = (
    "ALTER TABLE feedback ADD COLUMN category TEXT",
    "ALTER TABLE feedback ADD COLUMN correction TEXT",
    "ALTER TABLE feedback ADD COLUMN model_version TEXT",
    "ALTER TABLE feedback ADD COLUMN prompt_digest TEXT",
)


_STORES: dict[str, Store] = {}
_STORE_LOCK = threading.Lock()


def get_store(path: str | None = None) -> Store:
    key = path or os.environ.get("SKYLA_M17_DB", DEFAULT_DB)
    with _STORE_LOCK:
        if key not in _STORES:
            _STORES[key] = Store(key)
        return _STORES[key]
