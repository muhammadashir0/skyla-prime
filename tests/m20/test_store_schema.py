"""Schema-integrity tests for the M20 store.

These exist because of a real bug: the M20 feedback migration was placed *inside* the
SCHEMA script, next to the `feedback` table. The migration guard split the script at that
marker, so every table declared after `feedback` -- `memory_items`,
`training_contributions`, `arena_battles`, `documents` -- stopped being created. Nothing
that touched feedback noticed. The failure only appeared as `no such table:
training_contributions` from a completely different code path (consent).

The general lesson is pinned here: a store that opens successfully is not a store whose
schema is complete, so schema completeness is asserted table by table.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skyla.m17 import store as S  # noqa: E402


#: Every table the product depends on. If one of these is missing, some feature is
#: silently broken at runtime rather than at startup.
#: NOTE: `documents` and the arena tally live in the API's database, not this store --
#: votes are a column on `arena_battles`, not a separate table. Asserting tables this
#: store does not own is how a "schema" test starts failing for the wrong reason.
REQUIRED_TABLES = {
    "conversations", "messages", "consent", "feedback", "memory_items",
    "training_contributions", "arena_battles",
}


def _tables(st) -> set[str]:
    return {r["name"] for r in st._rows(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def test_every_required_table_exists(tmp_path):
    st = S.Store(str(tmp_path / "a.db"))
    missing = REQUIRED_TABLES - _tables(st)
    assert not missing, f"schema is missing tables: {sorted(missing)}"


def test_schema_script_is_not_split_by_a_marker(tmp_path):
    """Guards the specific mistake: a migration marker inside SCHEMA truncates it."""
    st = S.Store(str(tmp_path / "b.db"))
    # A truncated script would leave the LAST table in the declaration order missing.
    declared = [ln.split("IF NOT EXISTS")[1].split("(")[0].strip()
                for ln in S.SCHEMA.splitlines() if "CREATE TABLE IF NOT EXISTS" in ln]
    assert declared, "SCHEMA declares no tables at all"
    missing = set(declared) - _tables(st)
    assert not missing, f"declared but not created: {sorted(missing)}"


def test_migrations_are_idempotent(tmp_path):
    path = str(tmp_path / "c.db")
    S.Store(path)
    for _ in range(3):
        S.Store(path)          # reopening must not raise "duplicate column name"


def test_feedback_columns_exist(tmp_path):
    st = S.Store(str(tmp_path / "d.db"))
    cols = {r["name"] for r in st._rows("PRAGMA table_info(feedback)")}
    assert {"category", "correction", "model_version", "prompt_digest"} <= cols


def test_pre_m20_database_is_migrated_in_place(tmp_path):
    """A database created before the taxonomy existed must keep its rows and gain columns."""
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE feedback (id TEXT PRIMARY KEY, message_id TEXT NOT NULL,
            owner_id TEXT NOT NULL, rating TEXT NOT NULL, comment TEXT,
            created_at REAL NOT NULL);
        INSERT INTO feedback VALUES ('f1','m1','u1','down','old row',1.0);
    """)
    raw.commit()
    raw.close()

    st = S.Store(path)                       # opening applies migrations
    rows = st._rows("SELECT * FROM feedback")
    assert len(rows) == 1 and rows[0]["comment"] == "old row"
    assert rows[0]["category"] is None
