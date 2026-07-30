"""PostgreSQL + pgvector storage for ontology part nodes.

Table `ontology_nodes` is created idempotently at first access (and shipped in
db/init.sql for fresh deploys). Embedding resolution is shared with engineering
memory, so ontology search immediately benefits from a configured embedding
model and degrades to the local fallback like everything else.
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
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(name, category));
CREATE INDEX IF NOT EXISTS ontology_nodes_embedding_idx ON ontology_nodes
  USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS ontology_nodes_category_idx ON ontology_nodes(category, name);
"""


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
            created_by: str | None = None, validation: dict | None = None) -> str:
        """Insert or update by (name, category); returns node id."""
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
                     validation=EXCLUDED.validation, updated_at=now()
                   RETURNING id""",
                (i, node.name, node.category, node.description, node.model_dump_json(),
                 emb, status, source, created_by, json.dumps(validation or {}))).fetchone()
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
        with self._db() as c:
            if category:
                return c.execute("SELECT * FROM ontology_nodes WHERE category=%s ORDER BY name LIMIT %s", (category, limit)).fetchall()
            return c.execute("SELECT * FROM ontology_nodes ORDER BY category, name LIMIT %s", (limit,)).fetchall()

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
        """Hybrid ranking: 70% cosine + 30% full-text (language-neutral 'simple')."""
        self.ensure_schema()
        vec = self._vec(self._embed(query))
        limit = max(1, min(int(limit), 50))
        with self._db() as c:
            return c.execute(
                """SELECT id,name,category,description,payload,status,source,created_by,validation,created_at,updated_at,
                          (0.7*(1-(embedding <=> %s::vector))
                           + 0.3*LEAST(COALESCE(ts_rank(to_tsvector('simple', name||' '||description||' '||
                               COALESCE(payload->>'tags','')), plainto_tsquery('simple', %s)),0),1)) AS similarity
                   FROM ontology_nodes ORDER BY similarity DESC LIMIT %s""",
                (vec, query, limit)).fetchall()

    # ------------------------------------------------------------------ util
    @staticmethod
    def _embed(text: str) -> list[float]:
        from ai_gel.memory.store import EngineeringMemory
        return EngineeringMemory().embedding(text)

    @staticmethod
    def _vec(v: list[float]) -> str:
        return "[" + ",".join(f"{x:.8g}" for x in v) + "]"
