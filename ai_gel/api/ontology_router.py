"""Ontology REST surface: search, CRUD, LLM curation, seeding, instantiation."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ai_gel.ontology.models import PartNode, node_card
from ai_gel.ontology.store import OntologyStore

router = APIRouter(prefix="/v1/ontology", tags=["ontology"])


def _store() -> OntologyStore:
    return OntologyStore()


@router.get("/categories")
def categories():
    try:
        return {"items": _store().categories()}
    except Exception as e:
        raise HTTPException(503, str(e))


@router.get("/nodes")
def list_nodes(query: str | None = None, category: str | None = None, limit: int = 50,
               with_source: bool = False):
    try:
        if query:
            rows = _store().search(query, limit)
        else:
            rows = _store().list(category=category, limit=limit)
        return {"items": [(r if with_source else node_card(r)) for r in rows]}
    except Exception as e:
        raise HTTPException(503, str(e))


@router.get("/nodes/{node_id}")
def get_node(node_id: str):
    try:
        row = _store().get(node_id)
    except Exception as e:
        raise HTTPException(503, str(e))
    if not row:
        raise HTTPException(404, "ontology node not found")
    return dict(row)


class NodeIn(BaseModel):
    node: dict
    build_validate: bool = True  # build with defaults through the real engine


@router.post("/nodes")
def upsert_node(x: NodeIn):
    """Curator/human-authored single node; strict schema + optional build validation."""
    try:
        node = PartNode.model_validate(x.node)
    except Exception as e:
        raise HTTPException(422, f"invalid node: {str(e)[:400]}")
    warns = node.rule_warnings()
    hard = [w for w in warns if "not allowed" in w]
    if hard:
        raise HTTPException(422, "; ".join(hard))
    from ai_gel.ontology.curator import validate_build
    report = validate_build(node) if x.build_validate else {"build_ok": None}
    status = "validated" if report.get("build_ok") else "draft"
    try:
        nid = _store().add(node, status=status, source="api", created_by="user", validation=report)
    except Exception as e:
        raise HTTPException(503, str(e))
    return {"id": nid, "status": status, "warnings": warns, "validation": report}


@router.delete("/nodes/{node_id}")
def delete_node(node_id: str):
    try:
        if not _store().delete(node_id):
            raise HTTPException(404, "ontology node not found")
        return {"status": "deleted"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, str(e))


class CurateIn(BaseModel):
    topic: str = Field(min_length=3, max_length=2000)
    count: int = Field(default=6, ge=1, le=12)
    provider_id: str | None = None
    model: str | None = None
    build_validate: bool = True


@router.post("/curate")
def curate(x: CurateIn):
    """Strong-model batch generation of concise part nodes on a topic."""
    from ai_gel.ontology.curator import curate as _curate
    try:
        return _curate(x.topic, x.count, x.provider_id, x.model, x.build_validate)
    except Exception as e:
        raise HTTPException(502, str(e))


class SeedIn(BaseModel):
    build_validate: bool = True


@router.post("/seed")
def seed(x: SeedIn | None = None):
    """Load the curated seed library (build-validated by default)."""
    from ai_gel.ontology.curator import seed as _seed
    try:
        return _seed(validate=(x.build_validate if x else True))
    except Exception as e:
        raise HTTPException(503, str(e))


class InstantiateIn(BaseModel):
    parameters: dict = {}
    project_id: str | None = None
    name: str | None = Field(default=None, max_length=100)
    render_views: bool = False


@router.post("/nodes/{node_id}/instantiate")
def instantiate(node_id: str, x: InstantiateIn):
    """The weak-model contract: pick a node, override a few parameters, get STL/STL+STEP."""
    from ai_gel.ontology.instantiate import instantiate as _inst
    try:
        return _inst(node_id, x.parameters, x.project_id, x.name, x.render_views)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        raise HTTPException(422, str(e)[:400])


class AdviseIn(BaseModel):
    brief: str = Field(min_length=3, max_length=20000)
    limit: int = Field(default=5, ge=1, le=10)
    provider_id: str | None = None
    model: str | None = None
    build: bool = True
    project_id: str | None = None


@router.post("/advise")
def advise(x: AdviseIn):
    """Brief → ontology pick (+params by the consuming model) → build.

    This is the intended path when a weaker model drives the lab: node cards are
    compact, so the choice is cheap; every parameter still passes strict
    validation before the real engine runs."""
    from ai_gel.ontology.curator import advise as _advise
    try:
        return _advise(x.brief, x.provider_id, x.model, x.limit, x.build, x.project_id)
    except Exception as e:
        raise HTTPException(502, str(e))


# ---------------------------------------------------------------- versions & votes
class VoteIn(BaseModel):
    voter: str = Field(default="anonymous", max_length=80)
    value: int = Field(description="+1 или -1")
    note: str | None = Field(default=None, max_length=500)


@router.post("/nodes/{node_id}/vote")
def vote_node(node_id: str, x: VoteIn):
    """Community trust: один голос ±1 на (узел, голосующий); перевес разрешён."""
    try:
        return _store().vote(node_id, x.voter, x.value, x.note)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        raise HTTPException(503, str(e))


@router.get("/nodes/{node_id}/votes")
def list_votes(node_id: str):
    try:
        return {"items": _store().votes(node_id)}
    except Exception as e:
        raise HTTPException(503, str(e))


@router.get("/nodes/{node_id}/history")
def node_history(node_id: str, limit: int = 50):
    """Линейная история версий узла (новые первыми, без payload)."""
    try:
        return {"items": _store().history(node_id, limit)}
    except Exception as e:
        raise HTTPException(503, str(e))


@router.get("/nodes/{node_id}/versions/{version}")
def get_version(node_id: str, version: int):
    try:
        row = _store().get_version(node_id, version)
    except Exception as e:
        raise HTTPException(503, str(e))
    if not row:
        raise HTTPException(404, "ontology node version not found")
    return dict(row)


class RollbackIn(BaseModel):
    version: int = Field(ge=1)
    changed_by: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=500)


@router.post("/nodes/{node_id}/rollback")
def rollback_node(node_id: str, x: RollbackIn):
    """Откат = публикация старой версии как НОВОЙ последней (история не переписывается)."""
    try:
        nid = _store().rollback(node_id, x.version, x.changed_by, x.note)
        row = _store().get(nid)
        return {"id": nid, "version": int(row["version"]), "rolled_back_to": x.version}
    except LookupError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(503, str(e))


class BatchIn(BaseModel):
    rows: list[dict] = Field(min_length=1, max_length=200)
    name_template: str = Field(default="{name}_{i}", max_length=120)
    project_id: str | None = None


@router.post("/nodes/{node_id}/batch")
def batch_export(node_id: str, x: BatchIn):
    """Таблица параметров → серия реальных сборок → STL-файлы + manifest + zip."""
    from ai_gel.ontology.batch import batch_instantiate
    try:
        return batch_instantiate(node_id, x.rows, x.name_template, x.project_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        raise HTTPException(503, str(e))
