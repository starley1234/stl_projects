"""Deterministic second-stage reranker for hybrid RAG retrieval.

Stage 1 (SQL) returns `candidate_multiplier * limit` rows scored 75% cosine +
25% full-text with their graph neighbourhood. Stage 2 re-scores each candidate
with interpretable, auditable features — no extra model, no randomness:

  vsm        cosine similarity from stage 1 (0..1)
  keyword    full-text rank from stage 1 (0..1)
  coverage   fraction of significant query tokens that literally appear in the
             name+description (protects against embedding-blind terminology)
  graph      graph support = related nodes found within hop_depth (0..1)
  recency    0.5 ** (age_days / 365) — fresh engineering records preferred
  type_prior small constant nudges for decision-grade node types

Weights come from config rag.rerank_weights — everything is inspectable, and
the applied weights are returned alongside the rows.
"""
from __future__ import annotations

import math, re
from datetime import datetime, timezone

DEFAULT_WEIGHTS = {"vsm": 0.45, "keyword": 0.20, "coverage": 0.20,
                   "graph": 0.10, "recency": 0.05}

# Small priors: records that already carry engineering commitment rank slightly
# above raw documents/chunks with identical text features.
TYPE_PRIORS = {"cad_solution": 0.04, "ontology_instance": 0.03, "decision": 0.02,
               "artifact": 0.01, "document": 0.005, "document_chunk": 0.0}

_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]{3,}")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


def _age_days(value) -> float:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
    return 365.0  # unknown age → one year, neutral-ish


def rerank(query: str, rows: list[dict], limit: int,
           weights: dict | None = None, graph_boost_max: int = 5) -> tuple[list[dict], dict]:
    """Re-score candidate rows deterministically; returns (rows, meta)."""
    w = dict(DEFAULT_WEIGHTS)
    for k, v in (weights or {}).items():
        if k in w:
            try:
                w[k] = float(v)
            except (TypeError, ValueError):
                pass
    q_tokens = _tokens(query)
    out = []
    for r in rows:
        text = f"{r.get('name', '')} {r.get('description', '')}"
        coverage = (len(q_tokens & _tokens(text)) / len(q_tokens)) if q_tokens else 0.0
        related = r.get("related") or []
        graph = min(len(related) if isinstance(related, list) else 0, graph_boost_max) / graph_boost_max
        recency = 0.5 ** (_age_days(r.get("created_at")) / 365.0)
        features = {
            "vsm": float(r.get("vsm") or 0.0),
            "keyword": min(float(r.get("kw") or 0.0), 1.0),
            "coverage": coverage,
            "graph": graph,
            "recency": recency,
        }
        score = (w["vsm"] * features["vsm"] + w["keyword"] * features["keyword"]
                 + w["coverage"] * features["coverage"] + w["graph"] * features["graph"]
                 + w["recency"] * features["recency"]
                 + TYPE_PRIORS.get(str(r.get("node_type")), 0.0))
        row = dict(r)
        row["rerank_score"] = round(score, 6)
        row["rerank_features"] = {k: round(v, 4) for k, v in features.items()}
        out.append(row)
    out.sort(key=lambda r: (-r["rerank_score"], -float(r.get("similarity") or 0), str(r.get("id"))))
    meta = {"stage1_formula": "0.75*cosine + 0.25*fulltext", "weights": w,
            "type_priors": TYPE_PRIORS, "candidates": len(rows)}
    return out[:max(1, int(limit))], meta
