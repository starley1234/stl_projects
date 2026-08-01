"""MCP stdio server: `python -m ai_gel.mcp.server`.

Exposes the whole AI-GEL tool surface to any MCP-capable LLM host — the same
operations the REST API has: CAD builds, mesh inspection, static FEA, DFM/cost,
engineering documents, engineering memory (RAG), and autonomous agent sessions.
"""
from __future__ import annotations

import json
import uuid

from mcp.server.fastmcp import FastMCP

from ai_gel.core.runtime import ROOT
from ai_gel.core.geometry import inspect_mesh
from ai_gel.core.engine import EngineeringEngine
from ai_gel.core.schemas import EngineeringJobRequest
from ai_gel.core.security import job_file
from ai_gel.memory.store import EngineeringMemory, embedding_status as _emb_status
from ai_gel.cae.calculix import StaticFeaAdapter
from ai_gel.cae.schemas import StaticAnalysisRequest
from ai_gel.dfm.checker import check as _dfm_check, estimate as _cost_estimate
from ai_gel.cots.catalog import search as _cots_search, bom as _make_bom
from ai_gel.tools.documents import create_docx, read_docx, create_pdf, read_pdf

mcp = FastMCP('AI-GEL')


# ---------------- CAD / CAE ----------------

@mcp.tool()
def build_openscad(name: str, source: str, parameters: dict | None = None) -> dict:
    """Create, render and validate a parametric OpenSCAD design.

    Returns job id, metrics (watertight, volume, dims) and artifacts
    (STL, preview renders incl. front/top/right views, PDF report)."""
    req = EngineeringJobRequest(name=name, source=source, parameters=parameters or {})
    return EngineeringEngine().execute(req).model_dump()

@mcp.tool()
def list_jobs(limit: int = 20) -> list[dict]:
    """List recent CAD jobs (persisted on disk; survives restarts)."""
    out = []
    if ROOT.exists():
        for d in sorted((p for p in ROOT.iterdir() if p.is_dir() and p.name != 'agent_sessions'),
                        key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, min(limit, 200))]:
            f = d / 'result.json'
            if f.is_file():
                r = json.loads(f.read_text(encoding='utf-8'))
                out.append({'id': d.name, 'name': r.get('name'), 'state': r.get('state'),
                            'metrics': r.get('metrics')})
    return out

@mcp.tool()
def inspect_stl(path: str) -> dict:
    """Measure and validate a STL mesh (dims, watertight, components)."""
    from pathlib import Path
    return inspect_mesh(Path(path))

@mcp.tool()
def run_static_fea(request: dict) -> dict:
    """Run Gmsh→CalculiX linear static FEA from a validated request object."""
    d = ROOT / ('fea_' + uuid.uuid4().hex[:12])
    d.mkdir(parents=True)
    return StaticFeaAdapter().execute(StaticAnalysisRequest(**request), d)

@mcp.tool()
def dfm_check(path: str, process: str = 'fdm', nozzle_mm: float = 0.4) -> dict:
    """DFM heuristics for fdm/cnc/molding on a workspace STL."""
    return _dfm_check(job_file(path), process, nozzle_mm)

@mcp.tool()
def cost_estimate(path: str, density_g_cm3: float = 1.24, fill: float = 0.2) -> dict:
    """Rough material/time/cost estimate for FDM printing of a workspace STL."""
    return _cost_estimate(job_file(path), density_g_cm3, fill)


# ---------------- documents ----------------

@mcp.tool()
def create_spec_document(title: str, text: str = '', sections: list[dict] | None = None,
                         filename: str = 'spec') -> dict:
    """Create a Word (.docx) engineering document inside the workspace."""
    from ai_gel.tools.documents import create_docx as _cd
    p = ROOT / (filename.replace('/', '_') + '.docx')
    _cd(p, title, sections or [{'heading': 'Content', 'text': text}])
    return {'path': str(p)}

@mcp.tool()
def read_document(path: str) -> dict:
    """Read text back from a .docx or .pdf inside the workspace."""
    p = job_file(path)
    return {'text': read_docx(p) if p.suffix.lower() == '.docx' else read_pdf(p)}


# ---------------- engineering memory / RAG ----------------

@mcp.tool()
def memory_create_project(name: str, brief: str, metadata: dict | None = None) -> dict:
    """Create an engineering project in PostgreSQL memory."""
    return {'id': EngineeringMemory().add_project(name, brief, metadata)}

@mcp.tool()
def memory_add_node(project_id: str, node_type: str, name: str, description: str,
                    properties: dict | None = None) -> dict:
    """Add a semantic node (part, material, decision, artifact...)."""
    return {'id': EngineeringMemory().add_node(project_id, node_type, name, description, properties)}

@mcp.tool()
def memory_link(source_id: str, target_id: str, relation: str, properties: dict | None = None) -> dict:
    """Create an ontology edge between two memory nodes."""
    EngineeringMemory().link(source_id, target_id, relation, properties)
    return {'status': 'linked'}

@mcp.tool()
def retrieve_engineering_precedents(query: str, limit: int = 8, project_id: str | None = None) -> list[dict]:
    """Hybrid (vector+fulltext) semantic retrieval with bidirectional graph neighbourhood."""
    return EngineeringMemory().retrieve(query, limit, project_id=project_id)

@mcp.tool()
def memory_log_decision(project_id: str, problem: str, decision: str,
                        evidence: dict | None = None, change_set: dict | None = None,
                        outcome: str | None = None, job_id: str | None = None) -> dict:
    """Append to the design-rationale log (problem→evidence→decision→outcome)."""
    return {'id': EngineeringMemory().log_decision(project_id, problem, decision,
                                                   evidence, change_set, outcome, job_id)}

@mcp.tool()
def memory_ingest_document(project_id: str, title: str, text: str | None = None,
                           path: str | None = None, chunk_size: int = 1400) -> dict:
    """Ingest a document (raw text or workspace docx/pdf) into RAG as a linked chunk tree."""
    body_text = text or ''
    if path:
        p = job_file(path)
        body_text = body_text or (read_docx(p) if p.suffix.lower() == '.docx' else read_pdf(p))
    if len(body_text.strip()) < 20:
        return {'error': 'no text to ingest'}
    mem = EngineeringMemory()
    root = mem.add_node(project_id, 'document', title, body_text[:2000], {'length': len(body_text)})
    step = max(1, chunk_size - 180)
    prev = None
    n = 0
    for i in range(0, len(body_text), step):
        if n >= 200:
            break
        nid = mem.add_node(project_id, 'document_chunk', f'{title} part {n + 1}',
                           body_text[i:i + chunk_size], {'source_node': root, 'index': n})
        mem.link(root, nid, 'contains')
        if prev:
            mem.link(prev, nid, 'next_chunk')
        prev = nid
        n += 1
    return {'document_node': root, 'chunks': n}

@mcp.tool()
def embedding_diagnostics(probe: bool = False) -> dict:
    """Show the effective RAG embedding backend; with probe=true fires a real test call."""
    st = _emb_status()
    if probe:
        try:
            v = EngineeringMemory().embedding('AI-GEL embedding connection probe')
            st['probe'], st['measured_dimension'] = 'ok', len(v)
        except Exception as e:
            st['probe'], st['error'] = 'failed', str(e)[:300]
    return st


# ---------------- autonomous agent sessions ----------------

@mcp.tool()
def agent_session_start(brief: str, fields: dict | None = None, provider_id: str | None = None,
                        model: str | None = None, project_id: str | None = None,
                        max_iterations: int = 8, max_hours: float = 2.0) -> dict:
    """Start a long-running autonomous engineering session (design→build→optimize→docs→memory).

    Poll agent_session_events for intermediate results."""
    from ai_gel.agent_loop import Session, start_runner
    s = Session.create(brief, fields or {}, provider_id, model, project_id, max_iterations, max_hours)
    return {'id': s.id, 'runner': start_runner(s.id)}

@mcp.tool()
def agent_session_status(session_id: str) -> dict:
    """Full session state: status, iteration, metrics history, artifacts."""
    from ai_gel.agent_loop import Session
    return Session(session_id).load()

@mcp.tool()
def agent_session_events(session_id: str, after: int = 0) -> dict:
    """Incremental event feed (intermediate results); pass the returned `next` as next `after`."""
    from ai_gel.agent_loop import Session
    s = Session(session_id)
    evs = s.events_after(after)
    return {'events': evs, 'next': evs[-1]['n'] if evs else after, 'status': s.load()['status']}

@mcp.tool()
def agent_session_stop(session_id: str) -> dict:
    """Ask a running session to stop gracefully after the current step."""
    from ai_gel.agent_loop import Session
    Session(session_id).write_control({'stop': True})
    return {'status': 'stop_requested'}

@mcp.tool()
def agent_session_resume(session_id: str) -> dict:
    """Resume a stopped/failed session from its persisted cursor."""
    from ai_gel.agent_loop import Session, start_runner
    s = Session(session_id)
    st = s.load()
    s.write_control({'stop': False})
    st['status'] = 'queued'
    s.save(st)
    return {'id': session_id, 'runner': start_runner(session_id)}

@mcp.tool()
def agent_session_answer(session_id: str, answers: dict | None = None,
                         free_text: str | None = None, skip_questions: bool = False) -> dict:
    """Answer the agent's clarifying questions (session pauses in status awaiting_input)."""
    from ai_gel.agent_loop import Session, start_runner, apply_answers
    s = Session(session_id)
    st = s.load()
    if st.get('status') != 'awaiting_input':
        return {'error': f"session is {st.get('status')}, not awaiting_input"}
    applied = apply_answers(st, {} if skip_questions else (answers or {}), free_text)
    st['status'] = 'queued'
    s.save(st)
    s.write_control({'stop': False})
    s.emit('intake', 'Ответы приняты (MCP): ' + (', '.join(sorted(applied)) or 'пропущено'), {'applied': applied})
    return {'id': session_id, 'runner': start_runner(session_id), 'applied': applied}


# ---------------- LLM / COTS ----------------

@mcp.tool()
def list_providers() -> list[dict]:
    """List configured LLM providers (read directly from .env / config)."""
    from ai_gel.providers.service import ProviderService
    return ProviderService().list()

@mcp.tool()
def llm_chat(messages: list[dict], provider_id: str | None = None, model: str | None = None) -> dict:
    """Chat through the configured OpenAI-compatible provider."""
    from ai_gel.providers.service import ProviderService
    return ProviderService().chat(messages, provider_id, model)

@mcp.tool()
def consult_engineering_rag(brief: str, project_id: str | None = None,
                            provider_id: str | None = None, model: str | None = None) -> dict:
    """RAG-grounded engineering consultation: precedents + LLM plan."""
    import os
    from ai_gel.providers.service import ProviderService
    precedents = EngineeringMemory().retrieve(brief, limit=6) if os.getenv('AI_GEL_DATABASE_URL') else []
    context = '\n'.join(f"- [{p['node_type']}] {p['name']}: {p['description']} (similarity {p['similarity']:.3f})" for p in precedents)
    prompt = ("You are AI-GEL's engineering copilot. Provide a concise, safe next-step plan. "
              "Separate assumptions, required clarification, proposed CAD changes, required calculations, and DFM risks. "
              "Never claim a simulation was run unless stated below.\nUser brief:\n" + brief +
              "\nRelevant prior engineering records:\n" + (context or 'No validated precedent found.'))
    reply = ProviderService().chat([{'role': 'user', 'content': prompt}], provider_id, model)
    return {'answer': reply, 'precedents': precedents,
            'rag_status': 'semantic+ontology' if precedents else 'no precedents'}

@mcp.tool()
def cots_search(query: str) -> list[dict]:
    """Search the COTS catalog (NEMA17, M3, 608 bearings...)."""
    return _cots_search(query)


# ---------------- ontology (curated part nodes) ----------------

@mcp.tool()
def ontology_search(query: str, limit: int = 8, with_source: bool = False) -> list[dict]:
    """Semantic+fulltext search over ontology part nodes (concise curated parts)."""
    from ai_gel.ontology.store import OntologyStore
    from ai_gel.ontology.models import node_card
    return [(r if with_source else node_card(r)) for r in OntologyStore().search(query, limit)]


@mcp.tool()
def ontology_get_node(node_id: str) -> dict:
    """Full node payload incl. CAD template source."""
    from ai_gel.ontology.store import OntologyStore
    row = OntologyStore().get(node_id)
    if not row:
        return {"error": "not found"}
    return dict(row)


@mcp.tool()
def ontology_add_node(node: dict, validate: bool = True) -> dict:
    """Add/update one part node; strict schema + real build validation by default."""
    from ai_gel.ontology.models import PartNode
    from ai_gel.ontology.store import OntologyStore
    from ai_gel.ontology.curator import validate_build
    n = PartNode.model_validate(node)
    report = validate_build(n) if validate else {"build_ok": None}
    status = "validated" if report.get("build_ok") else "draft"
    nid = OntologyStore().add(n, status=status, source="mcp", created_by="mcp-client", validation=report)
    return {"id": nid, "status": status, "validation": report}


@mcp.tool()
def ontology_curate(topic: str, count: int = 6, provider_id: str | None = None,
                    model: str | None = None, validate: bool = True) -> dict:
    """Ask the configured (strong) model to author a batch of concise part nodes."""
    from ai_gel.ontology.curator import curate
    return curate(topic, count, provider_id, model, validate)


@mcp.tool()
def ontology_seed(validate: bool = False) -> dict:
    """Load the curated seed library into the ontology."""
    from ai_gel.ontology.curator import seed
    return seed(validate=validate)


@mcp.tool()
def ontology_instantiate(node_id: str, parameters: dict | None = None,
                         project_id: str | None = None, name: str | None = None) -> dict:
    """Build STL/STEP from a node: the downstream model only overrides a few parameters."""
    from ai_gel.ontology.instantiate import instantiate
    return instantiate(node_id, parameters or {}, project_id=project_id, name=name)


@mcp.tool()
def ontology_advise(brief: str, provider_id: str | None = None, model: str | None = None,
                    build: bool = False) -> dict:
    """Brief → node pick (+params) via the consuming model; honest fallback without LLM."""
    from ai_gel.ontology.curator import advise
    return advise(brief, provider_id, model, build=build)


# ---------------- simulations (EM 2D, channel flow) ----------------

@mcp.tool()
def sim_run_electrostatics(domain_mm: list[float], conductors: list[dict],
                           grid: list[int] | None = None, eps_r: float = 1.0,
                           probes: list[dict] | None = None) -> dict:
    """2D electrostatics: conductor regions (rect/disk, voltage) → V/E fields, energy, capacitance/m."""
    import uuid
    from ai_gel.cae.sim_schemas import EmRequest
    from ai_gel.cae.fields import solve_em
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_em(EmRequest(mode="electrostatics", domain_mm=domain_mm, conductors=conductors,
                              grid=grid or [81, 81], eps_r=eps_r, probes=probes or []), d)


@mcp.tool()
def sim_run_magnetostatics(domain_mm: list[float], currents: list[dict],
                           grid: list[int] | None = None, mu_r: float = 1.0,
                           probes: list[dict] | None = None) -> dict:
    """2D magnetostatics: wires/coils → A/B fields; single-wire case is checked vs Biot–Savart."""
    import uuid
    from ai_gel.cae.sim_schemas import EmRequest
    from ai_gel.cae.fields import solve_em
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_em(EmRequest(mode="magnetostatics", domain_mm=domain_mm, currents=currents,
                              grid=grid or [81, 81], mu_r=mu_r, probes=probes or []), d)


@mcp.tool()
def sim_run_channel_flow(height_mm: float, length_mm: float,
                         mean_velocity_m_s: float | None = None, flow_rate_l_min: float | None = None,
                         width_mm: float = 50.0, fluid: str = "water", solver: str = "auto") -> dict:
    """Developed channel flow: Re, Δp, velocity profile, friction; solver='openfoam' runs real FV."""
    import uuid
    from ai_gel.cae.sim_schemas import FlowRequest
    from ai_gel.cae.flow import solve_flow
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_flow(FlowRequest(height_mm=height_mm, length_mm=length_mm,
                                  mean_velocity_m_s=mean_velocity_m_s, flow_rate_l_min=flow_rate_l_min,
                                  width_mm=width_mm, fluid=fluid, solver=solver), d)

@mcp.tool()
def make_bom(items: list[dict]) -> dict:
    """Build a BOM from [{name|id, quantity, make_buy, source}]."""
    return _make_bom(items)


if __name__ == '__main__':
    mcp.run(transport='stdio')


@mcp.tool()
def ontology_vote(node_id: str, value: int, voter: str = "mcp-client", note: str | None = None) -> dict:
    """Vote +1/-1 for an ontology node (one vote per voter; re-voting replaces it)."""
    from ai_gel.ontology.store import OntologyStore
    return OntologyStore().vote(node_id, voter, value, note)


@mcp.tool()
def ontology_history(node_id: str, limit: int = 20) -> list[dict]:
    """Linear version history of an ontology node (newest first)."""
    from ai_gel.ontology.store import OntologyStore
    return OntologyStore().history(node_id, limit)


@mcp.tool()
def ontology_rollback(node_id: str, version: int, note: str | None = None) -> dict:
    """Re-publish an old version as the new latest one (history is never rewritten)."""
    from ai_gel.ontology.store import OntologyStore
    nid = OntologyStore().rollback(node_id, version, changed_by="mcp-client", note=note)
    row = OntologyStore().get(nid)
    return {"id": nid, "version": int(row["version"]), "rolled_back_to": version}


@mcp.tool()
def sim_run_thermal(domain_mm: list[float], sources: list[dict] | None = None,
                    fixed: list[dict] | None = None, material: str = "aluminum",
                    boundary: dict | None = None, grid: list[int] | None = None,
                    k_w_mk: float | None = None, probes: list[dict] | None = None) -> dict:
    """2D steady heat conduction (per unit depth): sources/fixed regions → T field,
    energy balance; verified vs exact 1D solutions."""
    import uuid
    from ai_gel.cae.sim_schemas_ext import ThermalRequest
    from ai_gel.cae.thermal import solve_thermal
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_thermal(ThermalRequest(domain_mm=domain_mm, sources=sources or [],
                                        fixed=fixed or [], material=material, k_w_mk=k_w_mk,
                                        boundary=boundary or {}, grid=grid or [81, 81],
                                        probes=probes or []), d)


@mcp.tool()
def sim_run_coil(turns: int, radius_mm: float, length_mm: float, wire_diameter_mm: float,
                 current_a: float = 1.0) -> dict:
    """Round coil: filament (Grover self + Maxwell mutual) vs Wheeler formula, B at
    centre; cross-method agreement reported honestly."""
    import uuid
    from ai_gel.cae.sim_schemas_ext import CoilRequest
    from ai_gel.cae.inductance import solve_coil
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_coil(CoilRequest(turns=turns, radius_mm=radius_mm, length_mm=length_mm,
                                  wire_diameter_mm=wire_diameter_mm, current_a=current_a), d)


@mcp.tool()
def sim_run_coax(a_mm: float, b_mm: float, eps_r: float = 1.0, mu_r: float = 1.0) -> dict:
    """Coaxial line: exact L'/C' and Z0; with gmsh+getdp runs an independent FEM check."""
    import uuid
    from ai_gel.cae.sim_schemas_ext import CoaxRequest
    from ai_gel.cae.getdp import solve_coax
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_coax(CoaxRequest(a_mm=a_mm, b_mm=b_mm, eps_r=eps_r, mu_r=mu_r), d)


@mcp.tool()
def sim_run_flow3d(case: str = "duct3d", stl_path: str | None = None,
                   height_mm: float = 2.0, width_mm: float = 6.0, length_mm: float = 40.0,
                   mean_velocity_m_s: float = 0.05, fluid: str = "water",
                   domain_scale: float = 6.0, reference_cd: float | None = None) -> dict:
    """3D flow: duct3d (OpenFOAM FV vs exact rectangular-duct series) or stl_external
    (blockMesh+snappyHexMesh+simpleFoam, Cd from built-in field integration)."""
    import uuid
    from ai_gel.cae.sim_schemas_ext import Flow3DRequest
    from ai_gel.cae.openfoam3d import solve_flow3d
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return solve_flow3d(Flow3DRequest(case=case, stl_path=stl_path, height_mm=height_mm,
                                      width_mm=width_mm, length_mm=length_mm,
                                      mean_velocity_m_s=mean_velocity_m_s, fluid=fluid,
                                      domain_scale=domain_scale, reference_cd=reference_cd), d)


@mcp.tool()
def ontology_batch(node_id: str, rows: list[dict], name_template: str = "{name}_{i}") -> dict:
    """Batch STL export: parameter table → build series → zip + manifest (honest per-row status)."""
    from ai_gel.ontology.batch import batch_instantiate
    return batch_instantiate(node_id, rows, name_template)


@mcp.tool()
def documents_gost_templates() -> dict:
    """Russian GOST (ESKD) document templates: names, codes, section structure."""
    from ai_gel.tools.gost_docs import GOST_TEMPLATES
    return {k: {"title": t.title, "doc_code": t.doc_code, "note": t.note,
                "sections": [h for h, _, _ in t.sections]}
            for k, t in GOST_TEMPLATES.items()}


@mcp.tool()
def documents_create_gost(filename: str, template: str = "specification",
                          fmt: str = "docx", product_name: str | None = None,
                          designation: str | None = None, org: str | None = None) -> dict:
    """Create a GOST 2.104/2.105 document (spec/explanatory note/test or calculation
    report) as docx or pdf with the ESKD title block (основная надпись)."""
    import re, uuid
    from ai_gel.tools.gost_docs import (GOST_TEMPLATES, template_sections,
                                        create_gost_docx, create_gost_pdf)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", filename or ""):
        raise ValueError("filename: latin/digits/._- only, up to 80 chars")
    if template not in GOST_TEMPLATES:
        raise ValueError(f"unknown template '{template}'; available: {sorted(GOST_TEMPLATES)}")
    if fmt not in ("docx", "pdf"):
        raise ValueError("fmt must be 'docx' or 'pdf'")
    tpl = GOST_TEMPLATES[template]
    _, sections = template_sections(template)
    ddir = ROOT / ("doc_" + filename); ddir.mkdir(parents=True, exist_ok=True)
    common = dict(title=tpl.title, sections=sections,
                  product_name=product_name or tpl.title,
                  designation=designation or f"AGEL-{uuid.uuid4().hex[:6].upper()}-{tpl.doc_code}",
                  org=org or "AI-GEL — генеративная инженерная лаборатория")
    p = ddir / f"{filename}.{fmt}"
    (create_gost_pdf if fmt == "pdf" else create_gost_docx)(p, **common)
    return {"path": str(p), "file": f"{ddir.name}/{p.name}",
            "template": template, "title": tpl.title}


# ---------------- parity: CAD (FreeCAD), VLM, image reconstruction ----------------

@mcp.tool()
def build_freecad(name: str, source: str) -> dict:
    """Create a parametric FreeCAD part from a Python Part build script.

    The script must create `doc` (App.newDocument) and add a Part::Feature; the
    adapter exports editable .FCStd + STEP + STL + render. Returns job id,
    metrics and artifacts."""
    req = EngineeringJobRequest(name=name, engine="freecad", source=source)
    return EngineeringEngine().execute(req).model_dump()


@mcp.tool()
def build_cad(name: str, source: str, engine: str = "openscad",
              parameters: dict | None = None) -> dict:
    """Generic CAD build: engine = openscad | freecad. Single entry point."""
    req = EngineeringJobRequest(name=name, engine=engine, source=source,
                                parameters=parameters or {})
    return EngineeringEngine().execute(req).model_dump()


@mcp.tool()
def get_job(job_id: str) -> dict:
    """Load a persisted CAD job result (metrics + artifacts)."""
    p = ROOT / job_id / "result.json"
    if not p.is_file():
        raise FileNotFoundError(f"job {job_id} not found")
    return json.loads(p.read_text(encoding="utf-8"))


@mcp.tool()
def vlm_audit(job_id: str, requirements: str, filename: str = "preview.png",
              provider_id: str | None = None, model: str | None = None) -> dict:
    """VLM visual audit of a job's render against requirements."""
    from ai_gel.vlm import audit_render
    from ai_gel.core.security import artifact_path
    return audit_render(artifact_path(job_id, filename), requirements, provider_id, model)


@mcp.tool()
def vlm_describe_part(image_path: str, notes: str = "",
                      provider_id: str | None = None, model: str | None = None) -> dict:
    """Reverse-engineer a mechanical part from an image (workspace path): photo →
    engineering spec + draft CAD source (no build)."""
    from ai_gel.vlm import describe_part
    return describe_part(job_file(image_path), notes, provider_id, model)


@mcp.tool()
def agent_reconstruct_from_image(image_path: str, notes: str = "",
                                 auto_build: bool = True, validate: bool = True,
                                 engine: str | None = None,
                                 provider_id: str | None = None, model: str | None = None,
                                 project_id: str | None = None) -> dict:
    """Full image→part pipeline (workspace image path): VLM describe → RAG
    precedents → CAD build → visual validation of the built model vs the photo."""
    from ai_gel.reconstruct import reconstruct
    return reconstruct(job_file(image_path), notes, auto_build=auto_build,
                       validate=validate, engine_override=engine,
                       provider_id=provider_id, model=model, project_id=project_id)


@mcp.tool()
def agent_session_list() -> list[dict]:
    """List autonomous agent sessions (newest first)."""
    from ai_gel.agent_loop import Session
    base = Session("x").dir.parent
    out = []
    if base.exists():
        for d in sorted(base.iterdir()):
            f = d / "session.json"
            if f.is_file():
                st = json.loads(f.read_text(encoding="utf-8"))
                out.append({"id": st["id"], "brief": st["brief"][:120],
                            "status": st["status"], "iteration": st["iteration"],
                            "artifacts": len(st["artifacts"])})
    return sorted(out, key=lambda z: z.get("updated_at", ""), reverse=True)


@mcp.tool()
def agent_clarify(brief: str, fields: dict | None = None) -> dict:
    """Readiness score + clarifying questions for a design brief (no LLM needed)."""
    from ai_gel.agent_interview import clarify
    r = clarify(brief, fields or {})
    return r.model_dump()


@mcp.tool()
def export_job_vtk(job_id: str) -> dict:
    """Convert a job's STL mesh to VTK (for ParaView/field post-processing)."""
    from ai_gel.cae.results import mesh_to_vtk
    return mesh_to_vtk((ROOT / job_id).resolve())


@mcp.tool()
def slice_model(stl_path: str, profile_path: str, output_name: str = "model.gcode") -> dict:
    """Slice a workspace STL with a CuraEngine profile → G-code (operator review required)."""
    from ai_gel.tools.manufacturing import slice_cura
    stl = job_file(stl_path)
    profile = job_file(profile_path)
    return slice_cura(stl, profile, stl.parent / output_name)


@mcp.tool()
def create_document_pdf(title: str, text: str = "", filename: str = "document") -> dict:
    """Create a simple PDF engineering document inside the workspace."""
    from ai_gel.tools.documents import create_pdf
    p = ROOT / (filename.replace("/", "_") + ".pdf")
    create_pdf(p, title, text)
    return {"path": str(p)}
