"""Config file, embedding diagnostics, FreeCAD adapter and agent engine selection."""
import importlib

import pytest

from ai_gel import config
from ai_gel.agent_loop import choose_engine, heuristic_design


def FreeCADAdapter_available() -> bool:
    try:
        from ai_gel.adapters.freecad import FreeCadAdapter
        FreeCadAdapter()
        return True
    except Exception:
        return False


def test_config_loads_yaml(tmp_path, monkeypatch):
    f = tmp_path / "c.yaml"
    f.write_text("""
providers:
  - name: p1
    kind: openai_compatible
    base_url: http://127.0.0.1:9/v1
    api_key: sk-test
    is_default: true
    default_model: m1
embedding: {base_url: http://127.0.0.1:9/v1, model: emb, dimensions: 768}
rag: {top_k: 5, hop_depth: 3}
""")
    monkeypatch.setenv("AI_GEL_CONFIG", str(f))
    importlib.reload(config)
    assert config.providers()[0]["name"] == "p1"
    assert config.embedding()["model"] == "emb"
    rcfg = config.rag()
    assert rcfg["top_k"] == 5 and rcfg["hop_depth"] == 3
    # дефолты реранкера подставляются всегда
    assert rcfg["rerank"] is True and rcfg["candidate_multiplier"] == 3
    monkeypatch.delenv("AI_GEL_CONFIG")
    importlib.reload(config)


def test_config_missing_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_GEL_CONFIG", str(tmp_path / "nope.yaml"))
    importlib.reload(config)
    assert config.load() == {}
    assert config.providers() == []
    monkeypatch.delenv("AI_GEL_CONFIG")
    importlib.reload(config)


def test_engine_selection():
    assert choose_engine("OpenSCAD please", {}) == "openscad"
    assert choose_engine("Сделай в FreeCAD деталь", {}) == "freecad"
    assert choose_engine("что угодно", {"engine": "freecad"}) == "freecad"
    assert choose_engine("что угодно", {"engine": "wrong"}) == "openscad"


def test_heuristic_freecad_spec_contains_script_and_no_optimize():
    spec = heuristic_design("сделай freecad деталь", {"load_n": 90, "engine": "freecad"}, None)
    assert spec["engine"] == "freecad"
    assert "import Part" in spec["openscad_source"]
    assert spec["optimize"] is None
    assert spec["_param_values"]["t"] >= 3


def test_embedding_status_fallback_without_config(monkeypatch):
    monkeypatch.delenv("AI_GEL_EMBEDDING_PROVIDER_ID", raising=False)
    monkeypatch.delenv("AI_GEL_OLLAMA_URL", raising=False)
    from ai_gel.memory.store import embedding_status
    st = embedding_status()
    assert st["backend"] in {"fallback", "provider-default"}


@pytest.mark.skipif(not FreeCADAdapter_available(), reason="FreeCAD not installed")
def test_freecad_adapter_builds_fcstd_step_stl(tmp_path):
    from ai_gel.adapters.freecad import FreeCadAdapter
    from ai_gel.agent_templates import freecad_bracket_script, bracket_parameters
    stl, png, log, views = FreeCadAdapter().build(
        freecad_bracket_script(bracket_parameters(90, 60)), {}, tmp_path)
    assert stl.is_file()
    assert (tmp_path / "model.FCStd").is_file()
    assert (tmp_path / "model.step").stat().st_size > 1000
    from ai_gel.core.geometry import inspect_mesh
    m = inspect_mesh(stl)
    assert m["watertight"] is True
