"""Regression tests for defects found during the bring-up review."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai_gel.api.main import app
from ai_gel.cae.calculix import StaticFeaAdapter
from ai_gel.cae.schemas import StaticAnalysisRequest, Material, FixedSupport, ForceLoad


def test_document_endpoint_rejects_path_traversal():
    """Document filenames must stay inside the workspace."""
    client = TestClient(app)
    r = client.post("/v1/tools/documents/docx", json={
        "title": "x", "text": "x", "filename": "../../escape"})
    assert r.status_code == 422


def test_document_endpoint_accepts_plain_name():
    client = TestClient(app)
    r = client.post("/v1/tools/documents/docx", json={
        "title": "ok", "text": "body", "filename": "spec_v1"})
    assert r.status_code == 200
    assert r.json()["path"].endswith("spec_v1.docx")


def test_slice_output_name_rejects_traversal():
    client = TestClient(app)
    r = client.post("/v1/tools/manufacturing/slice", json={
        "stl_path": "model.stl", "profile_path": "p.json", "output_name": "../x.gcode"})
    assert r.status_code == 422


def test_inp_nset_lines_stay_short():
    """CalculiX rejects keyword lines over ~256 characters; nsets must chunk."""
    points = np.zeros((2000, 3))
    tets = np.array([[i, i + 1, i + 2, i + 3] for i in range(0, 1996, 1)])[:1500]
    req = StaticAnalysisRequest(
        stl_path="unused.stl",
        material=Material(young_modulus_mpa=2100, poisson_ratio=0.38, yield_strength_mpa=45),
        fixed_supports=[FixedSupport(name="base", axis="z", value_mm=0)],
        forces=[ForceLoad(name="load", axis="z", value_mm=20, force_n=-100)],
    )
    fixed = list(range(1, 1001))
    loads = [(req.forces[0], list(range(1001, 2001)))]
    import tempfile, pathlib
    f = pathlib.Path(tempfile.mkdtemp()) / "static.inp"
    StaticFeaAdapter()._write_inp(f, points, tets, req, fixed, loads)
    lines = f.read_text().splitlines()
    assert all(len(l) <= 256 for l in lines)
    # every id appears exactly once across the chunked continuation lines
    start = lines.index("*NSET, NSET=FIXED") + 1
    end = lines.index("*BOUNDARY")
    ids = [int(x.strip()) for l in lines[start:end] for x in l.split(",")]
    assert ids == fixed


def test_queue_worker_requires_database_url(monkeypatch):
    monkeypatch.delenv("AI_GEL_DATABASE_URL", raising=False)
    from ai_gel.queue.worker import database_url
    with pytest.raises(RuntimeError):
        database_url()


def test_bootstrap_admin_token_flow(monkeypatch):
    """Break-glass bootstrap token must mint real tokens when auth is required."""
    import os
    from psycopg import connect
    url = os.environ.get("AI_GEL_TEST_DATABASE_URL",
                         "postgresql://ai_gel:ai_gel@127.0.0.1:5432/ai_gel")
    try:
        connect(url, connect_timeout=2).close()
    except Exception:
        pytest.skip("PostgreSQL test database is not reachable")
    monkeypatch.setenv("AI_GEL_AUTH_REQUIRED", "true")
    monkeypatch.setenv("AI_GEL_BOOTSTRAP_ADMIN_TOKEN", "agel_test_bootstrap")
    monkeypatch.setenv("AI_GEL_DATABASE_URL", url)
    client = TestClient(app)
    assert client.get("/v1/cots/search", params={"q": "m3"}).status_code == 401
    r = client.post("/v1/admin/tokens", json={"name": "pytest_admin", "role": "admin"},
                    headers={"Authorization": "Bearer agel_test_bootstrap"})
    if r.status_code == 500:  # duplicate name from an earlier run
        with connect(url) as c:
            c.execute("DELETE FROM api_tokens WHERE name='pytest_admin'")
        r = client.post("/v1/admin/tokens", json={"name": "pytest_admin", "role": "admin"},
                        headers={"Authorization": "Bearer agel_test_bootstrap"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert client.get("/v1/cots/search", params={"q": "m3"},
                      headers={"Authorization": f"Bearer {token}"}).status_code == 200
    with connect(url) as c:
        c.execute("DELETE FROM api_tokens WHERE name='pytest_admin'")
