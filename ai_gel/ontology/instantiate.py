"""Instantiate an ontology node into a real CAD job (STL/STEP/FCStd/preview)."""
from __future__ import annotations

import json, os

from ai_gel.core.engine import EngineeringEngine
from ai_gel.core.schemas import EngineeringJobRequest
from ai_gel.ontology.models import PartNode, node_card, resolve_parameters
from ai_gel.ontology.store import OntologyStore


def _literal(v) -> str:
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (int, float)):
        return repr(round(float(v), 6))
    return repr(str(v))


def instantiate(node_id: str, overrides: dict | None = None, project_id: str | None = None,
                name: str | None = None, render_views: bool = False) -> dict:
    """Validate parameters and build the node contract through the real engine.

    openscad: parameters are passed as -D overrides (template stays untouched).
    freecad: `name = value` header lines are injected before the build script
    (contract: the script uses those variables).
    """
    store = OntologyStore()
    row = store.get(node_id)
    if not row:
        raise LookupError(f"ontology node {node_id} not found")
    node = PartNode.model_validate(row["payload"])
    params = resolve_parameters(node, overrides or {})
    job_name = (name or node.name)[:100]
    if node.engine == "freecad":
        header = "\n".join(f"{k} = {_literal(v)}" for k, v in params.items())
        source = "# AI-GEL ontology parameters (injected)\n" + header + "\n\n" + node.source
        req_params: dict = {}
    else:
        source = node.source
        req_params = params
    req = EngineeringJobRequest(name=job_name, engine=node.engine, source=source,
                                parameters=req_params, render_views=render_views)
    try:
        result = EngineeringEngine().execute(req)
        ok = result.state.value == "succeeded"
    except Exception:
        try:
            store.record_use(node_id, ok=False)   # неуспешный запуск шаблона тоже статистика
        except Exception:
            pass
        raise
    try:
        store.record_use(node_id, ok=ok)           # успех/провал реальной сборки → success_rate
    except Exception:
        pass
    out = {"job": result.model_dump(), "node": node_card(store.get(node_id) or row),
           "parameters": params}
    # Lineage into engineering memory: the instance traceably descends from the node.
    if project_id and result.state.value == "succeeded" and os.getenv("AI_GEL_DATABASE_URL"):
        try:
            from ai_gel.memory.store import EngineeringMemory
            mem = EngineeringMemory()
            desc = (f"{node.description} | parameters: "
                    + json.dumps(params, ensure_ascii=False)[:300])
            n = mem.add_node(project_id, "ontology_instance", f"{node.name} ← ontology:{node_id}",
                             desc, {"ontology_node_id": str(row["id"]), "job_id": result.id,
                                    "parameters": params})
            for art in result.artifacts:
                a = mem.add_node(project_id, "artifact", art.kind, art.path, {"mime": art.mime})
                mem.link(n, a, "produces")
            out["memory_node"] = n
        except Exception as e:
            out["memory_error"] = str(e)[:200]
    return out
