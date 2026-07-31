"""Детерминированный реранкер памяти и общий ингест документов."""
import uuid
from datetime import datetime, timezone, timedelta

import pytest

from ai_gel.memory.rerank import rerank
from ai_gel.memory.store import EngineeringMemory
from ai_gel.memory.ingest import ingest_document


def _row(nid, vsm, kw=0.0, text="катушка трансформатор индуктивность",
         node_type="document_chunk", related=None, age_days=10):
    return {"id": nid, "node_type": node_type, "name": f"Узел {nid}",
            "description": text, "properties": {}, "project_id": "p",
            "project_name": "P", "vsm": vsm, "kw": kw,
            "similarity": 0.75 * vsm + 0.25 * min(kw, 1),
            "related": related or [],
            "created_at": datetime.now(timezone.utc) - timedelta(days=age_days)}


def test_rerank_promotes_coverage_and_recency_over_stale_high_vsm():
    stale = _row("a-stale", vsm=0.95, related=[], age_days=1500)
    stale["description"] = "совершенно другой текст без терминов запроса"
    fresh = _row("b-fresh", vsm=0.60, kw=0.8, related=[{"id": "x"}], age_days=5)
    rows, meta = rerank("катушка индуктивность", [stale, fresh], limit=5)
    assert meta["candidates"] == 2 and meta["weights"]["vsm"] == pytest.approx(0.45)
    assert rows[0]["id"] == "b-fresh"
    assert rows[0]["rerank_score"] > rows[1]["rerank_score"]
    assert set(rows[0]["rerank_features"]) == {"vsm", "keyword", "coverage", "graph", "recency"}


def test_rerank_limit_and_type_prior():
    rows = [_row(f"n{i}", vsm=0.50) for i in range(6)]
    rows[3]["node_type"] = "decision"
    out, meta = rerank("катушка индуктивность", rows, limit=3)
    assert len(out) == 3
    # decision-узел с тем же текстом получает prior и должен попасть в топ
    assert any(r["node_type"] == "decision" for r in out)
    scores = [r["rerank_score"] for r in out]
    assert scores == sorted(scores, reverse=True)


def test_rerank_handles_missing_fields():
    rows = [{"id": "x", "node_type": "artifact", "name": "катушка", "description": None}]
    out, meta = rerank("катушка", rows, limit=5)
    assert out[0]["id"] == "x" and out[0]["rerank_score"] >= 0


class _FakeDB:
    def __init__(self, rows): self._rows = rows
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params):
        class _R:
            def __init__(s, rows): s._rows = rows
            def fetchall(s): return s._rows
        # вернём кандидатов минус лишних (имитация LIMIT кандидатов)
        cand = int(params[4])
        return _R(self._rows[:cand])


def _mem(rows):
    m = EngineeringMemory.__new__(EngineeringMemory)
    m.url = "postgresql://fake"
    m._db = lambda: _FakeDB(rows)
    m.embedding = lambda text: [0.0] * 768
    return m


def test_retrieve_stage2_reranks_candidates(monkeypatch):
    rows = [_row(f"n{i}", vsm=0.9 - i * 0.02, text="теплоотвод алюминий профиль") for i in range(9)]
    rows[7]["description"] = "катушка индуктивность дроссель"  # полное покрытие запроса
    m = _mem(rows)
    out = m.retrieve("катушка индуктивность", limit=3, hop_depth=1)
    assert len(out) == 3
    assert out[0]["id"] == "n7"                      # coverage выиграл у высокого vsm
    meta = out[0]["rerank_meta"]
    assert meta["candidates"] >= 3 and "weights" in meta


def test_retrieve_rerank_disabled_keeps_stage1_order():
    rows = [_row(f"n{i}", vsm=0.9 - i * 0.05) for i in range(5)]
    out = _mem(rows).retrieve("катушка", limit=2, rerank=False)
    assert [r["id"] for r in out] == ["n0", "n1"]
    assert out[0]["rerank_meta"]["rerank"] == "disabled"


def test_ingest_document_chunks_links_versions():
    calls = {"nodes": [], "links": []}

    class FakeMem:
        def add_node(self, project_id, node_type, name, description, properties=None):
            nid = f"{node_type}-{len(calls['nodes'])}"
            calls["nodes"].append((node_type, name, properties or {}))
            return nid

        def link(self, src, dst, relation, properties=None):
            calls["links"].append((src, dst, relation))

    res = ingest_document(FakeMem(), "p", "ТЗ привод", "абзац про катушку. " * 300,
                          doc_type="requirement", chunk_size=500, overlap=100,
                          extra_props={"spec_rev": 3})
    assert res["chunks"] > 3
    types = [t for t, _, _ in calls["nodes"]]
    assert types[0] == "document" and set(types[1:]) == {"document_chunk"}
    # корень несёт версию спецификации — ревизии различимы в выдаче
    assert calls["nodes"][0][2]["spec_rev"] == 3
    rel = {r for _, _, r in calls["links"]}
    assert "contains" in rel and "next_chunk" in rel
    # contains-связи идут от корня ко всем чанкам
    root = res["document_node"]
    assert sum(1 for s, _, r in calls["links"] if s == root and r == "contains") == res["chunks"]
