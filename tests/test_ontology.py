"""Ontology: schema contracts, seed library builds, store, curator parsing, advise fallback."""
import os
import shutil

import pytest

from ai_gel.ontology.models import PartNode, ParamDef, resolve_parameters, node_card
from ai_gel.ontology.library import SEED_PARTS
from ai_gel.ontology.curator import parse_parts


def _mini_node(**kw):
    base = {"name": "demo_block", "description": "Тестовый блок с отверстием посередине.",
            "engine": "openscad", "source": "d=10;\ndifference(){cube([d,d,d]);translate([d/2,d/2,-1])cylinder(h=d+2,d=3);}",
            "parameters": [{"name": "d", "label": "Габарит", "default": 10.0, "min": 5, "max": 50}]}
    base.update(kw)
    return PartNode(**base)


def test_schema_rejects_bad_names():
    with pytest.raises(Exception):
        _mini_node(name="плохое имя! с*символами")
    with pytest.raises(Exception):
        _mini_node(description="короткое")
    with pytest.raises(Exception):
        ParamDef(name="Bad Name", label="x", default=1.0)


def test_resolve_parameters_contract():
    n = _mini_node(parameters=[{"name": "d", "label": "Габарит", "default": 10.0, "min": 5, "max": 50},
                               {"name": "style", "label": "Стиль", "default": "plain", "options": ["plain", "ribbed"]},
                               {"name": "split", "label": "Разрез", "default": False, "unit": "bool"}])
    out = resolve_parameters(n, {"d": 20, "style": "ribbed", "split": "true"})
    assert out == {"d": 20.0, "style": "ribbed", "split": True}
    with pytest.raises(ValueError, match="unknown"):
        resolve_parameters(n, {"nope": 1})
    with pytest.raises(ValueError, match="below min"):
        resolve_parameters(n, {"d": 1})
    with pytest.raises(ValueError, match="above max"):
        resolve_parameters(n, {"d": 999})
    with pytest.raises(ValueError, match="one of"):
        resolve_parameters(n, {"style": "gothic"})


def test_rule_warnings():
    n = _mini_node(parameters=[{"name": "never_used", "label": "x", "default": 1.0}],
                   source="// standalone demo source for warnings test\ncube([10,20,30]);")
    assert any("never used" in w for w in n.rule_warnings())
    bad = _mini_node(source="use <lib.scad>  // external libs are forbidden\ncube(10);")
    assert any("not allowed" in w for w in bad.rule_warnings())


def test_parse_parts_item_level_errors():
    ok = _mini_node().model_dump()
    text = '{"parts": [' + __import__("json").dumps(ok) + ', {"name": "x"}, {"garbage": true}]}'
    nodes, errors = parse_parts(text)
    assert len(nodes) == 1 and len(errors) == 2
    assert parse_parts("no json here")[1]


@pytest.mark.skipif(not shutil.which("openscad"), reason="OpenSCAD not installed")
@pytest.mark.parametrize("part", SEED_PARTS, ids=[p["name"] for p in SEED_PARTS])
def test_seed_parts_build_watertight(part, tmp_path, monkeypatch):
    monkeypatch.setenv("AI_GEL_WORKSPACE", str(tmp_path / "jobs"))
    import importlib
    import ai_gel.core.runtime
    importlib.reload(ai_gel.core.runtime)
    import ai_gel.core.engine, ai_gel.core.security
    importlib.reload(ai_gel.core.security)
    importlib.reload(ai_gel.core.engine)
    try:
        node = PartNode(**part)
        from ai_gel.ontology.curator import validate_build
        report = validate_build(node)
        assert report["build_ok"], f"{node.name}: {report.get('error', '')[:200]}"
        assert not [w for w in node.rule_warnings() if "not allowed" in w]
    finally:
        importlib.reload(ai_gel.core.runtime)
        importlib.reload(ai_gel.core.security)
        importlib.reload(ai_gel.core.engine)


HAS_DB = bool(os.getenv("AI_GEL_DATABASE_URL"))
db_only = pytest.mark.skipif(not HAS_DB, reason="no AI_GEL_DATABASE_URL")


@db_only
def test_store_roundtrip():
    from ai_gel.ontology.store import OntologyStore
    s = OntologyStore()
    s.ensure_schema()
    nid = s.add(_mini_node(name="pytest_roundtrip"), status="validated", source="test")
    row = s.get(nid)
    assert row and row["name"] == "pytest_roundtrip" and row["status"] == "validated"
    # upsert by (name, category) keeps id
    nid2 = s.add(_mini_node(name="pytest_roundtrip", description="Обновлённый узел для roundtrip теста."))
    assert nid2 == nid
    assert s.get(nid)["description"].startswith("Обновлённый")
    hits = s.search("roundtrip теста", limit=5)
    assert any(str(h["id"]) == nid for h in hits), [h["name"] for h in hits]
    card = node_card(s.get(nid))
    assert card["parameters"][0]["name"] == "d"
    assert any(c["category"] == "mechanical" for c in s.categories())
    assert s.delete(nid) is True and s.get(nid) is None


@db_only
def test_seed_and_advise_without_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_GEL_WORKSPACE", str(tmp_path / "jobs"))
    import importlib
    import ai_gel.core.runtime
    importlib.reload(ai_gel.core.runtime)
    import ai_gel.core.engine
    importlib.reload(ai_gel.core.engine)
    try:
        from ai_gel.ontology.curator import seed, advise
        r = seed(validate=False)
        assert r["seeded"] == len(SEED_PARTS)
        out = advise("нужна втулка с буртиком под ось", limit=3, build=False)
        assert out["status"] == "ok"
        if out["selection"] != "fallback-defaults":
            assert out["selection"] == "llm"
    finally:
        importlib.reload(ai_gel.core.runtime)
        importlib.reload(ai_gel.core.engine)


@db_only
@pytest.mark.skipif(not shutil.which("openscad"), reason="OpenSCAD not installed")
def test_instantiate_builds_real_job(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_GEL_WORKSPACE", str(tmp_path / "jobs"))
    import importlib
    import ai_gel.core.runtime
    importlib.reload(ai_gel.core.runtime)
    import ai_gel.core.engine
    importlib.reload(ai_gel.core.engine)
    try:
        from ai_gel.ontology.store import OntologyStore
        from ai_gel.ontology.instantiate import instantiate
        s = OntologyStore()
        s.ensure_schema()
        nid = s.add(_mini_node(name="pytest_instantiate_block"), source="test")
        out = instantiate(nid, {"d": 25})
        assert out["job"]["state"] == "succeeded"
        assert out["job"]["metrics"]["watertight"] is True
        assert out["parameters"]["d"] == 25.0
        with pytest.raises(ValueError, match="unknown"):
            instantiate(nid, {"d": 10, "extra": 1})
        s.delete(nid)
    finally:
        importlib.reload(ai_gel.core.runtime)
        importlib.reload(ai_gel.core.engine)
