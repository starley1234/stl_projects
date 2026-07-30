"""Curator pipeline: a strong LLM populates the ontology; a weak one consumes it.

- `curate()` asks the configured (strong) model for a batch of concise part
  nodes on a topic, strictly validates them, optionally build-validates each
  with the real CAD engine, and stores with an honest status.
- `advise()` is the consumer path: semantic search → compact cards → the
  (possibly weak) model returns {node_id, parameters}; robust fallback to the
  best candidate with defaults keeps the pipeline usable without any LLM.
"""
from __future__ import annotations

import json

from ai_gel.ontology.models import PartNode, node_card, resolve_parameters
from ai_gel.ontology.store import OntologyStore

SCHEMA_HINT = (
    '{"parts":[{"name":str,"category":str,"description":str(RU,1-2 sentences),'
    '"engine":"openscad"|"freecad","source":str,"parameters":[{"name":str,"label":str,'
    '"unit":str,"default":number|bool|str,"min":number?,"max":number?,"options":[str]?}],'
    '"tags":[str]}]}'
)

CURATE_RULES = (
    "Rules: parameters must be lowercase snake_case variables declared with defaults at "
    "the top of the source; openscad sources must be self-contained (no use/include), mm units, "
    "watertight CSG with >=0.5 mm overlaps at unions; freecad sources must be a headless Python "
    "script creating `doc`; keep each part minimal and geometrically real (no comments-only bodies); "
    "3-8 parameters per part; descriptions in Russian, 1-2 sentences."
)


def _chat(messages: list[dict], provider_id: str | None, model: str | None, temperature: float = 0.25) -> dict:
    from ai_gel.providers.service import ProviderService
    return ProviderService().chat(messages, provider_id, model, temperature=temperature)


def _extract_json(text: str) -> dict | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except Exception:
        return None


def validate_build(node: PartNode, render_views: bool = False) -> dict:
    """Push default parameters through the real engine. Returns a validation
    report — never a fabricated success."""
    from ai_gel.core.engine import EngineeringEngine
    from ai_gel.core.schemas import EngineeringJobRequest
    params = resolve_parameters(node, {})
    req = EngineeringJobRequest(name=f"ontology:{node.name}", engine=node.engine,
                                source=node.source, parameters=params,
                                render_views=render_views)
    r = EngineeringEngine().execute(req)
    ok = r.state.value == "succeeded" and r.metrics.get("watertight") is True
    return {"build_ok": ok, "job_id": r.id,
            "state": r.state.value, "watertight": r.metrics.get("watertight"),
            "volume_mm3": r.metrics.get("volume_mm3"),
            "error": r.message[:300] if r.state.value != "succeeded" else ""}


def parse_parts(text: str) -> tuple[list[PartNode], list[str]]:
    """Strictly parse the curator LLM reply; item-level errors never kill the batch."""
    data = _extract_json(text) or {}
    raw = data.get("parts") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return [], ["reply has no 'parts' array"]
    nodes, errors = [], []
    for i, item in enumerate(raw[:16]):
        try:
            node = PartNode.model_validate(item)
            warns = node.rule_warnings()
            if any("not allowed" in w for w in warns):
                errors.append(f"part[{i}] {node.name}: " + "; ".join(warns))
                continue
            nodes.append(node)
        except Exception as e:
            errors.append(f"part[{i}]: {str(e)[:200]}")
    return nodes, errors


def curate(topic: str, count: int = 6, provider_id: str | None = None, model: str | None = None,
           validate: bool = True) -> dict:
    """Ask the strong model for `count` part nodes on `topic`; validate + store."""
    store = OntologyStore()
    count = max(1, min(int(count), 12))
    prompt = (
        "RETURN_ONTOLOGY_CURATE. You are AI-GEL's ontology curator. Design a small library of "
        f"{count} concise reusable parametric MECHANICAL part nodes for the topic below. "
        "Reply with ONE JSON object only:\n" + SCHEMA_HINT + "\n" + CURATE_RULES +
        "\nTopic: " + topic)
    reply = _chat([{"role": "user", "content": prompt}], provider_id, model)
    nodes, errors = parse_parts(reply["text"])
    saved, by = [], f"{reply.get('provider')}/{reply.get('model')}"
    for node in nodes:
        report = validate_build(node) if validate else {"build_ok": None}
        status = "validated" if report.get("build_ok") else "draft"
        nid = store.add(node, status=status, source="curator", created_by=by, validation=report)
        saved.append({"id": nid, "name": node.name, "category": node.category,
                      "status": status, "validation": report})
    return {"topic": topic, "requested": count, "curated_by": by,
            "saved": saved, "rejected": errors,
            "validated": sum(1 for s in saved if s["status"] == "validated")}


def seed(validate: bool = True) -> dict:
    """Load the curated seed library (ai_gel/ontology/library.py)."""
    from ai_gel.ontology.library import SEED_PARTS
    store = OntologyStore()
    saved = []
    for raw in SEED_PARTS:
        node = PartNode.model_validate(raw)
        report = validate_build(node) if validate else {"build_ok": None}
        status = "validated" if report.get("build_ok") else "draft"
        nid = store.add(node, status=status, source="seed", created_by="ai_gel/library", validation=report)
        saved.append({"id": nid, "name": node.name, "category": node.category, "status": status})
    return {"seeded": len(saved), "validated": sum(1 for s in saved if s["status"] == "validated"), "items": saved}


def advise(brief: str, provider_id: str | None = None, model: str | None = None,
           limit: int = 5, build: bool = True, project_id: str | None = None) -> dict:
    """Consumer flow for a weak model: brief → candidates → pick + params → build.

    With candidates but no LLM the best candidate with default parameters is
    used and honestly marked selection='fallback-defaults'.
    """
    store = OntologyStore()
    rows = store.search(brief, limit=max(1, min(int(limit), 10)))
    cards = [node_card(r) for r in rows]
    if not cards:
        return {"status": "empty_ontology", "candidates": [],
                "hint": "Run POST /v1/ontology/seed or /v1/ontology/curate first"}
    chosen, params, reason, selection = None, {}, "", "llm"
    try:
        prompt = (
            "RETURN_ONTOLOGY_PICK. Choose the single best ontology node for the brief and set "
            "ONLY the parameters that the brief implies (else omit them). Reply with ONE JSON:\n"
            '{"node_id": str, "parameters": {..}, "reason": str}\n'
            "Brief: " + brief + "\nCandidates:\n" + json.dumps(cards, ensure_ascii=False))
        reply = _chat([{"role": "user", "content": prompt}], provider_id, model, temperature=0.1)
        data = _extract_json(reply["text"]) or {}
        nid = str(data.get("node_id") or "")
        chosen = next((c for c in cards if c["id"] == nid or c["name"] == nid), None)
        if chosen:
            params = data.get("parameters") or {}
            reason = str(data.get("reason", ""))[:200]
    except Exception:
        selection = "fallback-defaults" if chosen is None else selection
    if chosen is None:
        chosen, params, selection = cards[0], {}, "fallback-defaults"
        reason = "best semantic match; default parameters"
    out = {"status": "ok", "selection": selection, "reason": reason,
           "node": chosen, "candidates": [{"id": c["id"], "name": c["name"],
                                           "similarity": round(float(r.get("similarity") or 0), 3)}
                                          for c, r in zip(cards, rows)]}
    if build:
        from ai_gel.ontology.instantiate import instantiate
        out["build"] = instantiate(chosen["id"], params, project_id=project_id,
                                   name=f'{chosen["name"]} (advised)')
    else:
        out["parameters"] = params
    return out
