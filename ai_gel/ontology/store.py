"""PostgreSQL + pgvector storage for ontology part nodes.

Tables are created idempotently at first access (and shipped in db/init.sql for
fresh deploys). Embedding resolution is shared with engineering memory, so
ontology search immediately benefits from a configured embedding model and
degrades to the local fallback like everything else.

Versioning & community trust
-----------------------------
Every write goes through `add()` and is appended to `ontology_versions` — the
history is linear and never rewritten; a rollback is a *new* version carrying
an old payload. `ontology_votes` hold one ±1 vote per (node, voter) and feed
the node `score`; `record_use` accumulates build statistics from real
instantiations. Search ranks semantic relevance first and then nudges by
community trust: ±10% from votes and +0.03 scaled by measured build success
rate — inspectable numbers, no hidden weights.
"""
from __future__ import annotations

import json, os, uuid
from psycopg import connect
from psycopg.rows import dict_row

from ai_gel.ontology.models import PartNode

SCHEMA = """
CREATE TABLE IF NOT EXISTS ontology_nodes (
  id uuid PRIMARY KEY,
  name text NOT NULL,
  category text NOT NULL DEFAULT 'mechanical',
  description text NOT NULL,
  payload jsonb NOT NULL,
  embedding vector(768),
  status text NOT NULL DEFAULT 'draft',
  source text NOT NULL DEFAULT 'user',
  created_by text,
  validation jsonb NOT NULL DEFAULT '{}'::jsonb,
  version integer NOT NULL DEFAULT 1,
  score integer NOT NULL DEFAULT 0,
  uses integer NOT NULL DEFAULT 0,
  builds_ok integer NOT NULL DEFAULT 0,
  builds_fail integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(name, category));
CREATE INDEX IF NOT EXISTS ontology_nodes_embedding_idx ON ontology_nodes
  USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS ontology_nodes_category_idx ON ontology_nodes(category, name);
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS score integer NOT NULL DEFAULT 0;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS uses integer NOT NULL DEFAULT 0;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS builds_ok integer NOT NULL DEFAULT 0;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS builds_fail integer NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS ontology_versions (
  id uuid PRIMARY KEY,
  node_id uuid NOT NULL REFERENCES ontology_nodes(id) ON DELETE CASCADE,
  version integer NOT NULL,
  payload jsonb NOT NULL,
  description text NOT NULL,
  change_kind text NOT NULL DEFAULT 'update',
  changed_by text,
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(node_id, version));
CREATE INDEX IF NOT EXISTS ontology_versions_node_idx ON ontology_versions(node_id, version DESC);
CREATE TABLE IF NOT EXISTS ontology_votes (
  id uuid PRIMARY KEY,
  node_id uuid NOT NULL REFERENCES ontology_nodes(id) ON DELETE CASCADE,
  voter text NOT NULL,
  value integer NOT NULL CHECK (value IN (-1, 1)),
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(node_id, voter));
CREATE INDEX IF NOT EXISTS ontology_votes_node_idx ON ontology_votes(node_id);
"""

# Community-trust ranking knobs (see module docstring).
_VOTE_STEP = 0.02          # per score point, clamped to ±10%
_VOTE_CLAMP = 5
_SUCCESS_WEIGHT = 0.03     # scaled by measured build success rate
_SUCCESS_PRIOR = 0.5       # unused nodes are neutral


class OntologyStore:
    def __init__(self, url: str | None = None):
        self.url = url or os.getenv("AI_GEL_DATABASE_URL")

    def _db(self):
        if not self.url:
            raise RuntimeError("AI_GEL_DATABASE_URL is not configured")
        return connect(self.url, row_factory=dict_row)

    def ensure_schema(self, conn=None) -> None:
        stmts = [s.strip() for s in SCHEMA.split(";") if s.strip()]
        if conn is not None:
            for stmt in stmts:
                conn.execute(stmt)
            return
        with self._db() as c:                    # context exit COMMITS (close() would roll back)
            for stmt in stmts:
                c.execute(stmt)

    # ------------------------------------------------------------------ CRUD
    def add(self, node: PartNode, status: str = "draft", source: str = "user",
            created_by: str | None = None, validation: dict | None = None,
            note: str | None = None) -> str:
        """Insert or update by (name, category); bumps version + snapshots history."""
        self.ensure_schema()
        emb = self._vec(self._embed(node.name + " " + node.description + " " + " ".join(node.tags)))
        i = str(uuid.uuid4())
        with self._db() as c:
            row = c.execute(
                """INSERT INTO ontology_nodes(id,name,category,description,payload,embedding,status,source,created_by,validation)
                   VALUES(%s,%s,%s,%s,%s,%s::vector,%s,%s,%s,%s)
                   ON CONFLICT(name,category) DO UPDATE SET
                     description=EXCLUDED.description, payload=EXCLUDED.payload,
                     embedding=EXCLUDED.embedding, status=EXCLUDED.status,
                     source=EXCLUDED.source, created_by=EXCLUDED.created_by,
                     validation=EXCLUDED.validation,
                     version=ontology_nodes.version+1, updated_at=now()
                   RETURNING id, version, (xmax = 0) AS inserted""",
                (i, node.name, node.category, node.description, node.model_dump_json(),
                 emb, status, source, created_by, json.dumps(validation or {}))).fetchone()
            c.execute(
                """INSERT INTO ontology_versions(id,node_id,version,payload,description,change_kind,changed_by,note)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(node_id,version) DO NOTHING""",
                (str(uuid.uuid4()), str(row["id"]), int(row["version"]), node.model_dump_json(),
                 node.description, "create" if row["inserted"] else "update", created_by, note))
            return str(row["id"])

    def get(self, node_id: str) -> dict | None:
        self.ensure_schema()
        with self._db() as c:
            return c.execute("SELECT * FROM ontology_nodes WHERE id=%s", (node_id,)).fetchone()

    def get_by_name(self, name: str, category: str | None = None) -> dict | None:
        self.ensure_schema()
        with self._db() as c:
            if category:
                return c.execute("SELECT * FROM ontology_nodes WHERE name=%s AND category=%s", (name, category)).fetchone()
            return c.execute("SELECT * FROM ontology_nodes WHERE name=%s ORDER BY category LIMIT 1", (name,)).fetchone()

    def list(self, category: str | None = None, limit: int = 200) -> list[dict]:
        self.ensure_schema()
        limit = max(1, min(int(limit), 500))
        cols = ("SELECT id,name,category,description,payload,status,source,created_by,validation,"
                "version,score,uses,builds_ok,builds_fail,created_at,updated_at FROM ontology_nodes")
        with self._db() as c:
            if category:
                return c.execute(cols + " WHERE category=%s ORDER BY name LIMIT %s", (category, limit)).fetchall()
            return c.execute(cols + " ORDER BY category, name LIMIT %s", (limit,)).fetchall()

    def categories(self) -> list[dict]:
        self.ensure_schema()
        with self._db() as c:
            return c.execute("SELECT category, count(*) AS nodes FROM ontology_nodes GROUP BY category ORDER BY category").fetchall()

    def delete(self, node_id: str) -> bool:
        self.ensure_schema()
        with self._db() as c:
            cur = c.execute("DELETE FROM ontology_nodes WHERE id=%s", (node_id,))
            return cur.rowcount > 0

    def search(self, query: str, limit: int = 8) -> list[dict]:
        """Hybrid ranking: 70% cosine + 30% full-text, then community-trust nudge.

        trust = (1 + 0.02·clamp(score,±5)) → ±10% from votes
              + 0.03·(measured build success rate, prior 0.5)
        """
        self.ensure_schema()
        vec = self._vec(self._embed(query))
        limit = max(1, min(int(limit), 50))
        with self._db() as c:
            return c.execute(
                """SELECT id,name,category,description,payload,status,source,created_by,validation,
                          version,score,uses,builds_ok,builds_fail,created_at,updated_at,
                          (0.7*(1-(embedding <=> %s::vector))
                           + 0.3*LEAST(COALESCE(ts_rank(to_tsvector('simple', name||' '||description||' '||
                               COALESCE(payload->>'tags','')), plainto_tsquery('simple', %s)),0),1)) AS base_similarity,
                          ((0.7*(1-(embedding <=> %s::vector))
                           + 0.3*LEAST(COALESCE(ts_rank(to_tsvector('simple', name||' '||description||' '||
                               COALESCE(payload->>'tags','')), plainto_tsquery('simple', %s)),0),1))
                           * (1.0 + %s*LEAST(GREATEST(score,-%s),%s))
                           + %s * COALESCE(builds_ok::float/NULLIF(uses,0), %s)) AS similarity
                   FROM ontology_nodes ORDER BY similarity DESC LIMIT %s""",
                (vec, query, vec, query, _VOTE_STEP, _VOTE_CLAMP, _VOTE_CLAMP,
                 _SUCCESS_WEIGHT, _SUCCESS_PRIOR, limit)).fetchall()

    # ------------------------------------------------------- versions & votes
    def vote(self, node_id: str, voter: str, value: int, note: str | None = None) -> dict:
        """One ±1 vote per (node, voter); re-voting replaces the previous vote."""
        self.ensure_schema()
        value = int(value)
        if value not in (-1, 1):
            raise ValueError("vote value must be +1 or -1")
        voter = (voter or "anonymous").strip()[:80] or "anonymous"
        with self._db() as c:
            if not c.execute("SELECT 1 FROM ontology_nodes WHERE id=%s", (node_id,)).fetchone():
                raise LookupError(f"ontology node {node_id} not found")
            c.execute(
                """INSERT INTO ontology_votes(id,node_id,voter,value,note)
                   VALUES(%s,%s,%s,%s,%s)
                   ON CONFLICT(node_id,voter) DO UPDATE SET
                     value=EXCLUDED.value, note=EXCLUDED.note, updated_at=now()""",
                (str(uuid.uuid4()), node_id, voter, value, (note or "")[:500] or None))
            agg = c.execute(
                """SELECT COALESCE(SUM(value),0) AS score,
                          count(*) FILTER (WHERE value=1) AS up,
                          count(*) FILTER (WHERE value=-1) AS down
                   FROM ontology_votes WHERE node_id=%s""", (node_id,)).fetchone()
            c.execute("UPDATE ontology_nodes SET score=%s WHERE id=%s", (int(agg["score"]), node_id))
            return {"node_id": node_id, "score": int(agg["score"]),
                    "votes_up": int(agg["up"]), "votes_down": int(agg["down"]),
                    "your_vote": value, "voter": voter}

    def votes(self, node_id: str) -> list[dict]:
        self.ensure_schema()
        with self._db() as c:
            return c.execute("SELECT voter,value,note,created_at,updated_at FROM ontology_votes WHERE node_id=%s ORDER BY updated_at DESC", (node_id,)).fetchall()

    def record_use(self, node_id: str, ok: bool) -> None:
        """Called by instantiate(): accumulates real build statistics."""
        self.ensure_schema()
        col = "builds_ok" if ok else "builds_fail"
        with self._db() as c:
            c.execute(f"UPDATE ontology_nodes SET uses=uses+1, {col}={col}+1 WHERE id=%s", (node_id,))

    def history(self, node_id: str, limit: int = 50) -> list[dict]:
        """Version timeline, newest first (payload excluded — use get_version)."""
        self.ensure_schema()
        limit = max(1, min(int(limit), 200))
        with self._db() as c:
            return c.execute(
                """SELECT v.version, v.description, v.change_kind, v.changed_by, v.note, v.created_at,
                          jsonb_array_length(COALESCE(v.payload->'parameters','[]'::jsonb)) AS parameters
                   FROM ontology_versions v WHERE v.node_id=%s ORDER BY v.version DESC LIMIT %s""",
                (node_id, limit)).fetchall()

    def get_version(self, node_id: str, version: int) -> dict | None:
        self.ensure_schema()
        with self._db() as c:
            return c.execute(
                "SELECT * FROM ontology_versions WHERE node_id=%s AND version=%s",
                (node_id, int(version))).fetchone()

    def rollback(self, node_id: str, version: int, changed_by: str | None = None,
                 note: str | None = None) -> str:
        """Re-publish an old version as the NEW latest version (history stays linear)."""
        row = self.get(node_id)
        if not row:
            raise LookupError(f"ontology node {node_id} not found")
        snap = self.get_version(node_id, version)
        if not snap:
            raise LookupError(f"version {version} of node {node_id} not found")
        node = PartNode.model_validate(snap["payload"])
        return self.add(node, status=str(row.get("status") or "draft"),
                        source=str(row.get("source") or "user"),
                        created_by=changed_by or row.get("created_by"),
                        validation=row.get("validation") or {},
                        note=note or f"rollback to v{int(version)}")

    # ------------------------------------------------------------------ util
    @staticmethod
    def _embed(text: str) -> list[float]:
        from ai_gel.memory.store import EngineeringMemory
        return EngineeringMemory().embedding(text)

    @staticmethod
    def _vec(v: list[float]) -> str:
        return "[" + ",".join(f"{x:.8g}" for x in v) + "]"
