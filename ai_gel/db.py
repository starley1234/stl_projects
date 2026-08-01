"""Idempotent core-schema bootstrap for an external / self-managed database.

`db/init.sql` ships for the bundled compose postgres (run by the postgres image
on first init). For an **external** database — e.g. a PostgreSQL you run on
Windows — that file is never applied automatically. This module re-applies those
statements at startup so pointing DATABASE_URL at a fresh external DB "just
works" (after pgvector is installed there).

Every statement in init.sql is `CREATE/ALTER ... IF NOT EXISTS`, so re-running on
an already-initialized DB is a safe no-op. The pgvector extension
(`CREATE EXTENSION vector`) needs superuser privileges once; if it fails (missing
extension / no privileges) the error is reported so you can install it manually.
"""
from __future__ import annotations

from pathlib import Path

from psycopg import connect

INIT_SQL = Path(__file__).resolve().parent.parent / "db" / "init.sql"


def _split_statements(text: str) -> list[str]:
    """Split DDL into statements, dropping comment/blank lines (robust to ';' in
    CHECK constraints etc. — init.sql has none, but be safe)."""
    out: list[str] = []
    buf: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("--"):
            continue
        buf.append(line)
        if s.endswith(";"):
            out.append("\n".join(buf).strip())
            buf = []
    if buf:
        out.append("\n".join(buf).strip())
    return out


def ensure_core_schema(url: str | None) -> dict:
    """Apply db/init.sql idempotently to the configured database."""
    if not url:
        return {"applied": False, "reason": "no database url"}
    if not INIT_SQL.is_file():
        return {"applied": False, "reason": "db/init.sql not found"}
    statements = _split_statements(INIT_SQL.read_text(encoding="utf-8"))
    applied, errors = 0, []
    try:
        with connect(url) as c:
            for stmt in statements:
                try:
                    c.execute(stmt)
                    applied += 1
                except Exception as e:                       # e.g. CREATE EXTENSION w/o privileges
                    errors.append(str(e).splitlines()[0][:160])
    except Exception as e:
        return {"applied": 0, "reason": str(e)[:200], "errors": [str(e)[:200]]}
    return {"applied": applied, "statements": len(statements), "errors": errors[:12]}
