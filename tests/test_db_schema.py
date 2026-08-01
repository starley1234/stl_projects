"""Tests for the idempotent core-schema bootstrap (external DB support)."""
from __future__ import annotations

from ai_gel.db import _split_statements, ensure_core_schema, INIT_SQL


def test_split_init_sql_drops_comments_and_keeps_ddl():
    stmts = _split_statements(INIT_SQL.read_text(encoding="utf-8"))
    assert len(stmts) >= 20                      # init.sql has ~26 statements
    assert any("CREATE EXTENSION IF NOT EXISTS vector" in s for s in stmts)
    assert any("engineering_nodes" in s for s in stmts)
    # no stray comment-only fragments
    assert all(not s.strip().startswith("--") for s in stmts)


def test_split_handles_inline_checks_and_comments():
    txt = ("-- a comment\n"
           "CREATE TABLE t (x text, CHECK (x IN ('a','b')));\n"
           "\n"
           "ALTER TABLE t ADD COLUMN IF NOT EXISTS y int;\n")
    out = _split_statements(txt)
    assert len(out) == 2
    assert "CHECK (x IN ('a','b'))" in out[0]


def test_ensure_core_schema_no_url():
    r = ensure_core_schema(None)
    assert r["applied"] is False and "no database url" in r["reason"]
