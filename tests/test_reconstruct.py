"""Tests for image→part reconstruction, VLM describe/compare and MCP parity."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_gel import vlm, reconstruct


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6300010000000500010d0a0000000049454e44ae426082")


def test_vlm_describe_degrades_without_llm(monkeypatch, tmp_path):
    # ProviderService.chat raises when no provider/DB -> describe_part returns not_run.
    img = tmp_path / "ref.png"
    img.write_bytes(PNG)
    r = vlm.describe_part(img)
    assert r["status"] == "not_run"
    assert "reason" in r


def test_vlm_extract_json_helper():
    assert vlm._extract_json('noise {"a": 1, "b": [2,3]} trailing') == {"a": 1, "b": [2, 3]}
    assert vlm._extract_json("no json here") is None


def test_reconstruct_describe_not_run_short_circuits(monkeypatch, tmp_path):
    img = tmp_path / "ref.png"
    img.write_bytes(PNG)
    # Without LLM the pipeline returns at describe stage, no build attempted.
    r = reconstruct.reconstruct(img, auto_build=True, validate=True)
    assert r["status"] == "describe_not_run"
    assert r["describe"]["status"] == "not_run"
    assert "job" not in r  # build was not attempted


def test_reconstruct_runs_pipeline_with_fake_llm(monkeypatch, tmp_path):
    img = tmp_path / "ref.png"
    img.write_bytes(PNG)
    spec = {"name": "cube", "description": "test cube", "engine": "openscad",
            "cad_source": "cube([10,10,10]);", "parameters": {}, "assumptions": []}

    def fake_describe(image, notes="", provider_id=None, model=None):
        return {"status": "completed", "provider": "mock", "model": "m", "usage": {}, "spec": spec}

    monkeypatch.setattr(reconstruct, "describe_part", fake_describe)

    class FakeJob:
        state = type("S", (), {"value": "succeeded"})()
        metrics = {"volume_mm3": 1000.0, "watertight": True}
        artifacts = []

        def model_dump(self):
            return {"id": "abc", "state": "succeeded", "metrics": self.metrics, "artifacts": []}

    class FakeEngine:
        def execute(self, req):
            return FakeJob()

    monkeypatch.setattr(reconstruct, "EngineeringEngine", FakeEngine)
    # No DB configured -> precedents skipped; no render -> validation not_run.
    r = reconstruct.reconstruct(img, auto_build=True, validate=True)
    assert r["status"] == "reconstructed"
    assert r["spec"]["name"] == "cube"
    assert r["job"]["state"] == "succeeded"
    assert r["validation"]["status"] == "not_run"  # no preview render


def test_reconstruct_no_build_when_described_only(monkeypatch, tmp_path):
    img = tmp_path / "ref.png"
    img.write_bytes(PNG)
    spec = {"name": "x", "description": "d", "engine": "openscad", "cad_source": "cube([1,1,1]);"}

    def fake_describe(image, notes="", provider_id=None, model=None):
        return {"status": "completed", "provider": "mock", "model": "m", "usage": {}, "spec": spec}

    monkeypatch.setattr(reconstruct, "describe_part", fake_describe)
    r = reconstruct.reconstruct(img, auto_build=False, validate=True)
    assert r["status"] == "described"
    assert "job" not in r


def test_vlm_compare_images_degrades(monkeypatch, tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(PNG); b.write_bytes(PNG)
    r = vlm.compare_images(b, a, "cube")
    assert r["status"] == "not_run"


def test_mcp_has_parity_tools():
    """Every user-facing capability must have an MCP tool counterpart."""
    import ai_gel.mcp.server as s
    tools = set(s.mcp._tool_manager._tools.keys())
    required = {
        # CAD
        "build_openscad", "build_freecad", "build_cad", "list_jobs", "get_job",
        "inspect_stl",
        # CAE / analysis
        "run_static_fea", "export_job_vtk", "dfm_check", "cost_estimate", "slice_model",
        # VLM / image
        "vlm_audit", "vlm_describe_part", "agent_reconstruct_from_image",
        # agent
        "agent_session_start", "agent_session_list", "agent_session_status",
        "agent_session_events", "agent_session_stop", "agent_session_resume",
        "agent_session_answer", "agent_clarify", "consult_engineering_rag",
        # memory
        "memory_create_project", "memory_add_node", "memory_link",
        "retrieve_engineering_precedents", "memory_log_decision",
        "memory_ingest_document", "embedding_diagnostics",
        # docs / cots / llm
        "create_spec_document", "create_document_pdf", "read_document",
        "documents_gost_templates", "documents_create_gost",
        "cots_search", "make_bom", "list_providers", "llm_chat",
        # ontology
        "ontology_search", "ontology_instantiate", "ontology_curate", "ontology_seed",
        "ontology_advise", "ontology_vote", "ontology_history", "ontology_rollback",
        "ontology_batch",
        # sims
        "sim_run_channel_flow", "sim_run_coax", "sim_run_coil",
        "sim_run_electrostatics", "sim_run_magnetostatics", "sim_run_thermal",
        "sim_run_flow3d",
    }
    missing = required - tools
    assert not missing, f"missing MCP tools: {sorted(missing)}"


def test_reconstruct_endpoint_uploads(tmp_path, monkeypatch):
    """REST multipart endpoint saves the image and runs the pipeline (no LLM)."""
    from fastapi.testclient import TestClient
    # isolate workspace
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path / "ws"))
    import importlib
    import ai_gel.core.runtime as rt
    importlib.reload(rt)  # rebind ROOT
    import ai_gel.api.main as m
    importlib.reload(m)
    c = TestClient(m.app)
    r = c.post("/v1/agent/reconstruct", files={"image": ("r.png", PNG, "image/png")},
               data={"auto_build": "false", "do_validate": "false"})
    assert r.status_code == 200
    assert r.json()["status"] == "describe_not_run"
    # restore module state for subsequent tests
    importlib.reload(rt)
    importlib.reload(m)
