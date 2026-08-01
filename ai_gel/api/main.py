from __future__ import annotations
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from ai_gel.core.schemas import EngineeringJobRequest, JobResponse
from ai_gel.core.engine import EngineeringEngine
from ai_gel.observability import inc, render as metrics_render
from ai_gel.core.runtime import ROOT, find_tool
from ai_gel.core.geometry import inspect_mesh
from ai_gel.core.security import artifact_path, job_file
from ai_gel.vlm import audit_render
from ai_gel.cae.schemas import StaticAnalysisRequest
from ai_gel.cae.calculix import StaticFeaAdapter
from ai_gel.memory.store import EngineeringMemory
from ai_gel.projects import assert_project_access
from ai_gel.tools.documents import create_docx,read_docx,create_pdf,read_pdf
from contextlib import asynccontextmanager

@asynccontextmanager
async def _lifespan(app):
    # Providers come straight from .env (no DB registry) — nothing to sync.
    # Diagnostic: show which .env was loaded and the effective LLM provider(s),
    # so a misconfigured/stale LOCAL_LLM_URL is obvious at startup.
    try:
        from ai_gel import config as _cfg
        from ai_gel._env import DOTENV_INFO
        provs = _cfg.providers()
        src = f".env found: {DOTENV_INFO['path']}" if DOTENV_INFO.get('found') else ".env NOT found (using process env / compose env_file)"
        print(f"AI-GEL: config source — {src}")
        try:
            from ai_gel import config as _c2
            print(f"AI-GEL: database — {_c2.database().get('url_masked') or '<not configured>'}")
        except Exception:
            pass
        raw = DOTENV_INFO.get('raw') or {}
        if raw:
            print(f"AI-GEL: .env raw values — LOCAL_LLM_URL={raw.get('LOCAL_LLM_URL','<unset>')!r} "
                  f"LOCAL_LLM_MODEL={raw.get('LOCAL_LLM_MODEL','<unset>')!r} "
                  f"EMBEDDING_URL={raw.get('EMBEDDING_URL','<unset>')!r}")
        if DOTENV_INFO.get('duplicates'):
            print(f"AI-GEL: WARNING — duplicate keys in .env (FIRST wins): {DOTENV_INFO['duplicates']}")
            for k, items in (DOTENV_INFO.get('duplicate_detail') or {}).items():
                used = next((it for it in items if it.get('used')), items[0])
                others = [f"line {it['line']}={it['value']!r}" for it in items]
                print(f"AI-GEL:   {k}: " + " | ".join(others) + f"  -> using line {used['line']}")
        if provs:
            for p in provs:
                print(f"AI-GEL: provider '{p['name']}'{' (default)' if p.get('is_default') else ''} "
                      f"-> {p.get('base_url')} model={p.get('default_model')} "
                      f"key={'set' if _cfg.api_key_for(p) else 'none'}")
        else:
            print("AI-GEL: WARNING — no LLM provider configured. Set LOCAL_LLM_URL/MODEL in .env.")
    except Exception as e:
        print("AI-GEL: provider diagnostic skipped:", e)
    # Reconcile pgvector column dimension with EMBEDDING_DIMENSIONS (.env unify).
    try:
        from ai_gel import config as _cfg
        from ai_gel.memory.store import ensure_vector_dimensions
        if os.getenv('AI_GEL_DATABASE_URL'):
            emb = _cfg.embedding()
            dims = int(emb.get('dimensions', 768)) if emb else 768
            r = ensure_vector_dimensions(dims)
            if r.get('applied'):
                print("AI-GEL: vector dimension reconciled:", r['changed'])
    except Exception as e:
        print("AI-GEL: vector dimension reconcile skipped:", e)
    # Ontology autoseed on empty table (opt-in via config ontology.seed_on_boot).
    try:
        from ai_gel import config as _cfg
        from ai_gel.ontology.store import OntologyStore
        if os.getenv('AI_GEL_DATABASE_URL') and _cfg.ontology().get('seed_on_boot'):
            st = OntologyStore(); st.ensure_schema()
            if not st.list(limit=1):
                from ai_gel.ontology.curator import seed as _seed
                r = _seed(validate=False)
                print(f"AI-GEL: ontology seeded ({r['seeded']} nodes)")
    except Exception as e:
        print("AI-GEL: ontology autoseed skipped:", e)
    # Early DB connectivity probe — surface auth/credential problems at startup
    # (instead of a confusing mid-session "RAG недоступен") with the exact fix.
    try:
        from ai_gel import config as _cfg
        url = _cfg.database().get('url')
        if url:
            from psycopg import connect as _connect
            with _connect(url, connect_timeout=5) as _c:
                _c.execute('SELECT 1')
            DB_PROBE.update(connected=True, error='')
            print("AI-GEL: database connection OK")
            # Auto-apply the core schema (idempotent) so an external/fresh DB works
            # without manually running db/init.sql.
            try:
                from ai_gel.db import ensure_core_schema
                r = ensure_core_schema(url)
                if r.get("applied"):
                    print(f"AI-GEL: core schema ensured ({r['applied']}/{r['statements']} statements)")
                if r.get("errors"):
                    print(f"AI-GEL:   schema notes: {r['errors'][:3]}")
            except Exception as se:
                print("AI-GEL: schema bootstrap skipped:", se)
        else:
            print("AI-GEL: database not configured (RAG/memory disabled)")
    except Exception as e:
        msg = str(e)[:300]
        DB_PROBE.update(connected=False, error=msg)
        print(f"AI-GEL: WARNING — database connection failed: {msg}")
        low = msg.lower()
        if 'authentication failed' in low or 'password' in low or 'role' in low:
            print("AI-GEL:   → credential mismatch. PostgreSQL sets POSTGRES_PASSWORD ONLY on the")
            print("AI-GEL:     first volume init. Reset the volume and rebuild:")
            print("AI-GEL:       docker compose down -v && docker compose up -d --build")
            print("AI-GEL:     and make sure POSTGRES_PASSWORD matches the password in DATABASE_URL.")
        elif 'resolve' in low or 'timeout' in low or 'refused' in low:
            print("AI-GEL:   → the DB host is not reachable from the container. For a host-side DB use")
            print("AI-GEL:     host.docker.internal (Docker Desktop) or the DB's network address.")
    yield

app = FastAPI(title="AI-GEL", version="0.5.0", description="Open-source autonomous generative engineering lab", lifespan=_lifespan)
engine=EngineeringEngine(); jobs:dict[str,JobResponse]={}
DB_PROBE: dict = {"connected": False, "error": ""}

from ai_gel.api.ontology_router import router as _ontology_router
from ai_gel.api.sim_router import router as _sim_router
app.include_router(_ontology_router)
app.include_router(_sim_router)

@app.get('/version')
def version():
    import platform, fastapi, pydantic
    return {'app': 'AI-GEL', 'api': '0.5.0', 'git_sha': os.getenv('AI_GEL_GIT_SHA', 'dev'),
            'python': platform.python_version(), 'fastapi': fastapi.__version__,
            'pydantic': pydantic.VERSION, 'platform': platform.platform()}

@app.get('/v1/config')
def public_config():
    """Non-secret configuration view for the UI status/settings panel."""
    from ai_gel import config as _cfg
    from ai_gel._env import DOTENV_INFO
    emb = _cfg.embedding()
    providers_view = [{'name': p['name'], 'kind': p.get('kind'), 'base_url': p.get('base_url'),
                       'is_default': bool(p.get('is_default')), 'default_model': p.get('default_model'),
                       'has_key': bool(_cfg.api_key_for(p))} for p in _cfg.providers()]
    mcp = _cfg.mcp()
    return {'app': _cfg.app(), 'database': {'enabled': _cfg.database().get('enabled'),
            'url_masked': _cfg.database().get('url_masked'),
            'connected': DB_PROBE.get('connected', False), 'error': DB_PROBE.get('error', '')},
            'dotenv': {'found': DOTENV_INFO.get('found'), 'path': DOTENV_INFO.get('path'),
                       'raw': DOTENV_INFO.get('raw') or {}, 'duplicates': DOTENV_INFO.get('duplicates') or [],
                       'duplicate_detail': DOTENV_INFO.get('duplicate_detail') or {}},
            'embedding': {'configured': bool(emb.get('base_url') and emb.get('model')),
                          'dimensions': int(emb.get('dimensions', 768)) if emb else 768,
                          'model': emb.get('model')},
            'providers': providers_view,
            'mail': {'enabled': _cfg.mail().get('enabled')},
            'messengers': {'telegram': _cfg.messengers().get('telegram_enabled')},
            'mcp': {'count': mcp['count'], 'servers': list(mcp['servers'].keys())},
            'agent': _cfg.agent()}
@app.get('/health')
def health():
    from ai_gel.memory.store import embedding_status
    tools={'openscad':bool(find_tool('openscad')),'freecad':bool(find_tool('FreeCADCmd') or find_tool('freecadcmd') or os.getenv('AI_GEL_FREECAD_PYTHON')),'gmsh':bool(find_tool('gmsh')),'calculix':bool(find_tool('ccx')),'openfoam':bool(find_tool('icoFoam'))}
    try: emb=embedding_status()
    except Exception as e: emb={'backend':'error','detail':str(e)[:200]}
    return {'status':'ok','tools':tools,'database':bool(os.getenv('AI_GEL_DATABASE_URL')),
            'database_connected':DB_PROBE.get('connected',False),'database_error':DB_PROBE.get('error',''),'embedding':emb}
@app.post('/v1/jobs',response_model=JobResponse)
def create_job(request:EngineeringJobRequest):
    inc('cad_jobs'); r=engine.execute(request);jobs[r.id]=r; inc('cad_jobs_succeeded' if r.state.value=='succeeded' else 'cad_jobs_failed'); return r
@app.get('/v1/jobs/{job_id}',response_model=JobResponse)
def get_job(job_id:str):
    if job_id not in jobs: raise HTTPException(404,'Job not found in this API process')
    return jobs[job_id]
@app.get('/v1/jobs')
def list_jobs(limit:int=50):
    # History survives API restarts: result.json is persisted per job directory.
    out=[]
    if ROOT.exists():
        for d in sorted((p for p in ROOT.iterdir() if p.is_dir() and p.name!='agent_sessions'),key=lambda p:p.stat().st_mtime,reverse=True)[:max(1,min(limit,200))]:
            f=d/'result.json'
            if f.is_file():
                try:
                    r=json.loads(f.read_text(encoding='utf-8'));m=r.get('metrics',{})
                    out.append({'id':d.name,'name':r.get('name','(unnamed)'),'state':r.get('state','?'),
                                'volume_mm3':m.get('volume_mm3'),'watertight':m.get('watertight'),
                                'artifacts':len(r.get('artifacts',[])),'modified':d.stat().st_mtime})
                except Exception: continue
    return {'items':out}
@app.get('/v1/artifacts/{job_id}/{filename}')
def artifact(job_id:str,filename:str):
    try: return FileResponse(artifact_path(job_id, filename))
    except FileNotFoundError: raise HTTPException(404,'Artifact not found')
@app.post('/v1/tools/mesh/inspect')
def mesh_inspect(path:str):
    try: return inspect_mesh(job_file(path))
    except (PermissionError, FileNotFoundError) as e: raise HTTPException(403,str(e))
@app.post('/v1/cae/static')
def static_fea(request:StaticAnalysisRequest):
    # The input mesh must live inside the workspace; a raw absolute path would
    # hand Gmsh/CalculiX read access to any file on the host.
    import uuid
    try: request.stl_path=str(job_file(request.stl_path))
    except (PermissionError,FileNotFoundError) as e: raise HTTPException(403,str(e))
    d=ROOT/('fea_'+uuid.uuid4().hex[:12]);d.mkdir(parents=True)
    try: return StaticFeaAdapter().execute(request,d)
    except Exception as e: raise HTTPException(422,str(e))
class ProjectIn(BaseModel): name:str; brief:str; metadata:dict={}
class NodeIn(BaseModel): project_id:str; node_type:str; name:str; description:str; properties:dict={}
class SearchIn(BaseModel): query:str; limit:int=Field(default=8,ge=1,le=50); project_id:str|None=None
@app.post('/v1/memory/projects')
def project(x:ProjectIn,request:Request):
    try:
     i=EngineeringMemory().add_project(x.name,x.brief,x.metadata)
     if getattr(request.state,'token_id',None):
      with connect(os.environ['AI_GEL_DATABASE_URL']) as c:c.execute('UPDATE projects SET owner_token_id=%s WHERE id=%s',(request.state.token_id,i))
     return {'id':i}
    except Exception as e:raise HTTPException(503,str(e))
@app.post('/v1/memory/nodes')
def node(x:NodeIn):
    try:return {'id':EngineeringMemory().add_node(x.project_id,x.node_type,x.name,x.description,x.properties)}
    except Exception as e:raise HTTPException(503,str(e))
class EdgeIn(BaseModel): source_id:str; target_id:str; relation:str=Field(min_length=1,max_length=80); properties:dict={}
@app.post('/v1/memory/edges')
def edge(x:EdgeIn,request:Request):
    try:
     pid=x.properties.pop('project_id',None)
     if pid: assert_project_access(request,pid,write=True)
     EngineeringMemory().link(x.source_id,x.target_id,x.relation,x.properties);return {'status':'linked'}
    except Exception as e:raise HTTPException(503,str(e))
@app.post('/v1/memory/search')
def memory_search(x:SearchIn):
    try:return {'items':EngineeringMemory().retrieve(x.query,x.limit,project_id=x.project_id)}
    except Exception as e:raise HTTPException(503,str(e))
@app.get('/v1/memory/embeddings/status')
def embeddings_status():
    from ai_gel.memory.store import embedding_status
    return embedding_status()
@app.post('/v1/memory/embeddings/test')
def embeddings_test():
    # Actionable answer to "RAG не подключается": fires a real probe through the
    # effective backend and reports the measured dimension against the schema.
    from ai_gel.memory.store import embedding_status
    try:
        v=EngineeringMemory().embedding('AI-GEL embedding connection probe: planetary gear mounting')
        st=embedding_status(); st['probe']='ok'; st['measured_dimension']=len(v)
        return st
    except Exception as e:
        st=embedding_status(); st['probe']='failed'; st['error']=str(e)[:400]
        raise HTTPException(503,st)
class DocumentIn(BaseModel): title:str; text:str=''; sections:list[dict]=[]; filename:str=Field(default='document',pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$')
class IngestIn(BaseModel):
    project_id:str; title:str=Field(min_length=1,max_length=300); text:str|None=None; path:str|None=None
    doc_type:str=Field(default='engineering_document',max_length=80)
    chunk_size:int=Field(default=1400,ge=400,le=8000); overlap:int=Field(default=180,ge=0,le=1000)
@app.post('/v1/memory/ingest')
def memory_ingest(x:IngestIn):
    # Ингест документа в RAG: текст нарезается чанками с перекрытием, каждый чанк —
    # семантический узел, обвязанный рёбрами вокруг узла-источника.
    text=x.text or ''
    if x.path:
        try:
            p=job_file(x.path); text=text or (read_docx(p) if p.suffix.lower()=='.docx' else read_pdf(p))
        except (PermissionError,FileNotFoundError) as e: raise HTTPException(403,str(e))
    if len(text.strip())<20: raise HTTPException(422,'no text to ingest (pass text or a readable docx/pdf path)')
    try:
        mem=EngineeringMemory()
        root=mem.add_node(x.project_id,'document',x.title,text[:2000],{'doc_type':x.doc_type,'length':len(text)})
        step=max(1,x.chunk_size-x.overlap); chunks=[text[i:i+x.chunk_size] for i in range(0,len(text),step)]
        prev=None
        for i,ch in enumerate(chunks[:200]):
            nid=mem.add_node(x.project_id,'document_chunk',f'{x.title} part {i+1}',ch,{'source_node':root,'index':i})
            mem.link(root,nid,'contains')
            if prev: mem.link(prev,nid,'next_chunk')
            prev=nid
        return {'document_node':root,'chunks':min(len(chunks),200)}
    except Exception as e:raise HTTPException(503,str(e))
@app.post('/v1/tools/documents/docx')
def docx(x:DocumentIn):
    p=ROOT/(x.filename+'.docx'); create_docx(p,x.title,x.sections or [{'heading':'Content','text':x.text}]);return {'path':str(p)}
@app.post('/v1/tools/documents/pdf')
def pdf(x:DocumentIn):
    p=ROOT/(x.filename+'.pdf'); create_pdf(p,x.title,x.text);return {'path':str(p)}

class GostDocIn(BaseModel):
    filename: str
    template: str = 'specification'                  # ключ из GOST_TEMPLATES
    fmt: str = 'docx'                                # docx | pdf
    product_name: str | None = None
    designation: str | None = None
    org: str | None = None
    title: str | None = None                         # переопределить наименование документа
    sections: list[dict] | None = None               # или свой набор секций

@app.get('/v1/tools/documents/gost/templates')
def gost_templates():
    from ai_gel.tools.gost_docs import GOST_TEMPLATES
    return {'templates': {k: {'title': t.title, 'doc_code': t.doc_code, 'note': t.note,
                              'sections': [h for h, _, _ in t.sections]}
                          for k, t in GOST_TEMPLATES.items()}}

@app.post('/v1/tools/documents/gost')
def gost_document(x: GostDocIn):
    """Документ по шаблону ЕСКД (ГОСТ 2.104/2.105) — docx или pdf с основной надписью."""
    from ai_gel.tools.gost_docs import (GOST_TEMPLATES, template_sections,
                                        create_gost_docx, create_gost_pdf)
    try:
        import re, uuid
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', x.filename):
            raise ValueError('filename: только латиница/цифры/._-, до 80 символов')
        if x.template not in GOST_TEMPLATES and not x.sections:
            raise ValueError(f"неизвестный шаблон '{x.template}'; доступные: {sorted(GOST_TEMPLATES)}")
        tpl = GOST_TEMPLATES.get(x.template)
        title = x.title or (tpl.title if tpl else x.filename)
        _, sections = template_sections(x.template) if tpl else (None, [])
        sections = x.sections or [{'heading': h, 'structural': st, 'text': t}
                                  for h, st, t in (tpl.sections if tpl else [])]
        common = dict(title=title,
                      product_name=x.product_name or title,
                      designation=x.designation or f'AGEL-{uuid.uuid4().hex[:6].upper()}-{tpl.doc_code if tpl else "ДК"}',
                      org=x.org or 'AI-GEL — генеративная инженерная лаборатория')
        ddir = ROOT/('doc_'+x.filename); ddir.mkdir(parents=True, exist_ok=True)
        if x.fmt == 'pdf':
            p = ddir/(x.filename+'.pdf'); create_gost_pdf(p, sections=sections, **common)
        elif x.fmt == 'docx':
            p = ddir/(x.filename+'.docx'); create_gost_docx(p, sections=sections, **common)
        else:
            raise ValueError("fmt: 'docx' или 'pdf'")
        return {'path': str(p), 'file': p.name,
                'artifact': f'/v1/artifacts/{ddir.name}/{p.name}',
                'template': x.template, 'title': title}
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        raise HTTPException(500, str(e))

@app.get('/v1/tools/documents/read')
def read_document(path:str):
    try:
        p=job_file(path); return {'text':read_docx(p) if p.suffix.lower()=='.docx' else read_pdf(p)}
    except (PermissionError, FileNotFoundError) as e: raise HTTPException(403,str(e))

class VisualAuditIn(BaseModel):
    job_id: str
    filename: str = 'preview.png'
    requirements: str = Field(min_length=5, max_length=10000)
    provider_id: str|None = None
    model: str|None = None
@app.post('/v1/tools/vlm/audit')
def visual_audit(x:VisualAuditIn):
    try: return audit_render(artifact_path(x.job_id,x.filename),x.requirements,x.provider_id,x.model)
    except FileNotFoundError: raise HTTPException(404,'Preview not found')
    except Exception as e: raise HTTPException(502,str(e))

# ------------------------------------------------- image -> part (VLM + RAG)
def _save_upload(image: UploadFile) -> Path:
    """Persist an uploaded image into the workspace and return its path."""
    import uuid
    raw = image.file.read()
    if not raw:
        raise HTTPException(422, 'empty image upload')
    ext = '.png'
    fn = (image.filename or '').lower()
    for e in ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif'):
        if fn.endswith(e):
            ext = e
            break
    d = ROOT / ('img_' + uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    p = d / ('reference' + ext); p.write_bytes(raw)
    return p

@app.post('/v1/tools/vlm/describe')
async def vlm_describe(image: UploadFile = File(...), notes: str = Form(''),
                       provider_id: str | None = Form(None), model: str | None = Form(None)):
    """VLM reverse-engineering: a photo of a part → structured engineering spec + draft CAD source."""
    from ai_gel.vlm import describe_part
    p = _save_upload(image)
    try:
        return {'image': str(p), **describe_part(p, notes, provider_id, model)}
    except Exception as e:
        raise HTTPException(502, str(e))

@app.post('/v1/agent/reconstruct')
async def reconstruct_from_image(image: UploadFile = File(...), notes: str = Form(''),
                                 auto_build: bool = Form(True), do_validate: bool = Form(True),
                                 engine: str | None = Form(None),
                                 provider_id: str | None = Form(None), model: str | None = Form(None),
                                 project_id: str | None = Form(None)):
    """Full image→part pipeline: VLM describe → RAG precedents → CAD build → visual validation vs the photo."""
    from ai_gel.reconstruct import reconstruct
    p = _save_upload(image)
    try:
        return reconstruct(p, notes, auto_build=auto_build, validate=do_validate,
                           engine_override=engine, provider_id=provider_id, model=model,
                           project_id=project_id)
    except Exception as e:
        raise HTTPException(502, str(e))

class OptimizationIn(BaseModel):
    request: EngineeringJobRequest
    plan: dict
    project_id: str|None = None
@app.post('/v1/agent/optimize')
def agent_optimize(x:OptimizationIn):
    from ai_gel.agent import AutonomousEngineeringAgent, OptimizationPlan
    try: return AutonomousEngineeringAgent().optimize_geometry(x.request,OptimizationPlan(**x.plan),x.project_id)
    except Exception as e: raise HTTPException(422,str(e))
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from ai_gel.agent_interview import clarify
from ai_gel.dfm.checker import check as dfm_check, estimate as cost_estimate
from ai_gel.cots.catalog import search as cots_search, bom as make_bom
class ClarifyIn(BaseModel): brief:str; fields:dict={}
@app.post('/v1/agent/clarify')
def clarification(x:ClarifyIn): return clarify(x.brief,x.fields)
class DecisionIn(BaseModel): project_id:str; problem:str; decision:str; evidence:dict={}; change_set:dict={}; outcome:str|None=None; job_id:str|None=None
@app.post('/v1/memory/decisions')
def decision(x:DecisionIn):
 try:return {'id':EngineeringMemory().log_decision(**x.model_dump())}
 except Exception as e:raise HTTPException(503,str(e))
@app.get('/v1/memory/projects/{project_id}/rationale')
def rationale(project_id:str,request:Request):
 try:
  assert_project_access(request,project_id);return {'items':EngineeringMemory().rationale(project_id)}
 except Exception as e:raise HTTPException(503,str(e))
class DfmIn(BaseModel): path:str; process:str=Field(pattern='^(fdm|cnc|molding)$'); nozzle_mm:float=.4; tool_radius_mm:float=3
@app.post('/v1/tools/dfm/check')
def dfm(x:DfmIn):
 try:return dfm_check(job_file(x.path),x.process,x.nozzle_mm,x.tool_radius_mm)
 except Exception as e:raise HTTPException(422,str(e))
class CostIn(BaseModel): path:str; density_g_cm3:float=1.24; fill:float=.2; print_speed_mm3_s:float=8; cost_per_kg:float=25
@app.post('/v1/tools/cost/estimate')
def cost(x:CostIn):
 try:return cost_estimate(job_file(x.path),x.density_g_cm3,x.fill,x.print_speed_mm3_s,x.cost_per_kg)
 except Exception as e:raise HTTPException(422,str(e))
@app.get('/v1/cots/search')
def cots(q:str): return {'items':cots_search(q)}
@app.post('/v1/bom')
def bom(items:list[dict]): return make_bom(items)
@app.get('/',response_class=HTMLResponse)
def ui(): return (Path(__file__).parent.parent/'web'/'index.html').read_text()
class AnnotationIn(BaseModel): point_mm:list[float]=Field(min_length=3,max_length=3); normal:list[float]=Field(min_length=3,max_length=3); kind:str=Field(pattern='^(fixed_support|force)$'); magnitude_n:float|None=None; tolerance_mm:float=.15
@app.post('/v1/cae/annotations/to-boundary')
def annotation_to_boundary(x:AnnotationIn):
 # Convert a picked point/normal into the plane-selector contract used by StaticFeaAdapter.
 axis='xyz'[max(range(3),key=lambda i:abs(x.normal[i]))]
 out={'name':'browser annotation','axis':axis,'value_mm':x.point_mm['xyz'.index(axis)],'tolerance_mm':x.tolerance_mm}
 if x.kind=='force':
  if x.magnitude_n is None: raise HTTPException(422,'magnitude_n is required for force')
  out['force_n']=x.magnitude_n
 return {'kind':x.kind,'boundary':out,'note':'Review selected plane and sign before solving; a face click maps to a coordinate-plane selector.'}
from ai_gel.providers.service import ProviderService
class ProviderIn(BaseModel):
 id:str|None=None; name:str; kind:str=Field(pattern='^(openai_compatible|openrouter)$'); base_url:str; api_key_env:str|None=None; proxy_url:str|None=None; proxy_env:str|None=None; enabled:bool=True; is_default:bool=False; default_model:str|None=None; config:dict={}
class ChatIn(BaseModel): messages:list[dict]; provider_id:str|None=None; model:str|None=None; temperature:float=Field(default=.2,ge=0,le=2)
@app.get('/v1/providers')
def providers():
 try:return {'items':ProviderService().list()}
 except Exception as e:raise HTTPException(503,str(e))
@app.post('/v1/providers')
def provider_upsert(x:ProviderIn):
 """Providers are sourced from .env only — runtime registration is ignored.
    Configure LOCAL_LLM_*/OPENROUTER_LLM_* in .env and restart."""
 return {'id':x.name,'note':'providers are read from .env; this call is a no-op'}
@app.get('/v1/providers/{provider_id}/health')
def provider_health(provider_id:str):
 try:
  models=ProviderService().models(provider_id);return {'status':'ok','model_count':len(models)}
 except Exception as e:raise HTTPException(502,str(e))
@app.get('/v1/providers/{provider_id}/models')
def provider_models(provider_id:str):
 try:return {'items':ProviderService().models(provider_id)}
 except Exception as e:raise HTTPException(502,str(e))
@app.post('/v1/assistant/chat')
def assistant_chat(x:ChatIn):
 try:return ProviderService().chat(x.messages,x.provider_id,x.model,temperature=x.temperature)
 except Exception as e:raise HTTPException(502,str(e))
from ai_gel.solvers.external import OpenFoamAdapter,ElmerAdapter,GetDPAdapter
from psycopg import connect
import os, json, uuid
from ai_gel.agent_loop import Session as AgentSession, start_runner as agent_start_runner

class AgentSessionIn(BaseModel):
    brief:str=Field(min_length=10,max_length=20000)
    fields:dict={}
    project_id:str|None=None; provider_id:str|None=None; model:str|None=None
    max_iterations:int=Field(default=8,ge=1,le=50)
    max_hours:float=Field(default=2.0,gt=0,le=48)
@app.post('/v1/agent/sessions')
def agent_session_create(x:AgentSessionIn):
    s=AgentSession.create(x.brief,x.fields,x.provider_id,x.model,x.project_id,x.max_iterations,x.max_hours)
    mode=agent_start_runner(s.id)
    return {'id':s.id,'runner':mode,'status':'queued'}
@app.get('/v1/agent/sessions')
def agent_session_list():
    out=[]
    base=(AgentSession('x').dir).parent
    if base.exists():
        for d in sorted(base.iterdir()):
            f=d/'session.json'
            if f.is_file():
                try:
                    st=json.loads(f.read_text(encoding='utf-8'))
                    out.append({'id':st['id'],'brief':st['brief'][:120],'status':st['status'],
                                'iteration':st['iteration'],'artifacts':len(st['artifacts']),
                                'created_at':st['created_at'],'updated_at':st['updated_at']})
                except Exception: continue
    return {'items':sorted(out,key=lambda z:z['updated_at'],reverse=True)}
def _agent_session_or_404(session_id:str)->AgentSession:
    if not session_id.replace('-','').isalnum(): raise HTTPException(400,'bad session id')
    s=AgentSession(session_id)
    if not s.exists(): raise HTTPException(404,'Agent session not found')
    return s
@app.get('/v1/agent/sessions/{session_id}')
def agent_session_status(session_id:str):
    s=_agent_session_or_404(session_id)
    return {'session':s.load(),'event_count':len(s.events_after(0,100000))}
@app.get('/v1/agent/sessions/{session_id}/events')
def agent_session_events(session_id:str,after:int=0):
    s=_agent_session_or_404(session_id)
    evs=s.events_after(after)
    return {'events':evs,'next':(evs[-1]['n'] if evs else after),'status':s.load()['status']}
@app.post('/v1/agent/sessions/{session_id}/stop')
def agent_session_stop(session_id:str):
    s=_agent_session_or_404(session_id); s.write_control({'stop':True})
    return {'status':'stop_requested'}
@app.post('/v1/agent/sessions/{session_id}/resume')
def agent_session_resume(session_id:str):
    s=_agent_session_or_404(session_id); st=s.load()
    if st['status'] not in ('stopped','failed','done','awaiting_input'): raise HTTPException(409,f"session is {st['status']}")
    if st['status']=='done': raise HTTPException(409,'session is done; start a new one for further work')
    s.write_control({'stop':False}); st['status']='queued'; s.save(st)
    mode=agent_start_runner(s.id)
    return {'id':s.id,'runner':mode,'status':'queued'}

class AgentAnswersIn(BaseModel):
    answers: dict = {}
    free_text: str | None = Field(default=None, max_length=4000)
    skip_questions: bool = False

@app.post('/v1/agent/sessions/{session_id}/answers')
def agent_session_answers(session_id:str, x:AgentAnswersIn):
    """Answer the agent's clarifying questions (session is in awaiting_input)."""
    from ai_gel.agent_loop import apply_answers
    s=_agent_session_or_404(session_id); st=s.load()
    if st['status']!='awaiting_input': raise HTTPException(409,f"session is {st['status']}, not awaiting_input")
    applied=apply_answers(st, {} if x.skip_questions else x.answers, x.free_text)
    if x.skip_questions: applied['skipped']=True
    st['status']='queued'; s.save(st); s.write_control({'stop':False})
    s.emit('intake','Ответы пользователя приняты: '+(', '.join(sorted(applied)) or 'пропущено'),{'applied':applied})
    mode=agent_start_runner(s.id)
    return {'id':s.id,'runner':mode,'status':'queued','applied':applied}
@app.get('/v1/agent/sessions/{session_id}/files/{relpath:path}')
def agent_session_file(session_id:str,relpath:str):
    s=_agent_session_or_404(session_id)
    try: p=s.safe_file(relpath)
    except PermissionError: raise HTTPException(403,'path escapes session')
    if not p.is_file(): raise HTTPException(404,'file not found')
    return FileResponse(p)

@app.get('/v1/agent/sessions/{session_id}/listing')
def agent_session_listing(session_id:str):
    """List files in a session dir + linked job dirs (diagnostic for missing artifacts)."""
    s=_agent_session_or_404(session_id); st=s.load()
    def _files(d):
        out=[]
        p=(s.dir/d).resolve() if not Path(d).is_absolute() else Path(d)
        if p.is_dir():
            for f in sorted(p.iterdir()):
                if f.is_file(): out.append({'name':f.name,'size':f.stat().st_size})
        return out
    job_ids=sorted({a.get('job_id') for a in st.get('artifacts',[]) if a.get('job_id')})
    return {'session_files':_files('.'),'job_dirs':{jid:_files(f"../{jid}") for jid in job_ids},
            'workspace_root':str(ROOT),'artifacts':st.get('artifacts',[])}

class QueueIn(BaseModel): kind:str=Field(pattern='^(cad|agent|sim)$'); payload:dict
@app.post('/v1/queue')
def enqueue(x:QueueIn):
 url=os.getenv('AI_GEL_DATABASE_URL')
 if not url:raise HTTPException(503,'AI_GEL_DATABASE_URL is not configured')
 i=str(uuid.uuid4())
 with connect(url) as c:c.execute('INSERT INTO queued_jobs(id,kind,payload) VALUES(%s,%s,%s)',(i,x.kind,json.dumps(x.payload)))
 return {'id':i,'state':'queued'}
@app.get('/v1/queue/{job_id}')
def queued(job_id:str):
 url=os.getenv('AI_GEL_DATABASE_URL')
 if not url:raise HTTPException(503,'AI_GEL_DATABASE_URL is not configured')
 with connect(url) as c:r=c.execute('SELECT id,kind,state,result,error,created_at,started_at,finished_at FROM queued_jobs WHERE id=%s',(job_id,)).fetchone()
 if not r:raise HTTPException(404,'Queued job not found')
 return dict(zip(['id','kind','state','result','error','created_at','started_at','finished_at'],r))
class AnnotationSaveIn(AnnotationIn): project_id:str|None=None; job_id:str; payload:dict={}
@app.post('/v1/projects/annotations')
def save_annotation(x:AnnotationSaveIn,request:Request):
 if x.project_id: assert_project_access(request,x.project_id,write=True)
 url=os.getenv('AI_GEL_DATABASE_URL')
 if not url:raise HTTPException(503,'AI_GEL_DATABASE_URL is not configured')
 i=str(uuid.uuid4())
 with connect(url) as c:c.execute('INSERT INTO engineering_annotations(id,project_id,job_id,kind,point_mm,normal,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',(i,x.project_id,x.job_id,x.kind,json.dumps(x.point_mm),json.dumps(x.normal),json.dumps(x.payload)))
 return {'id':i}
@app.get('/v1/projects/{project_id}/annotations')
def annotations(project_id:str,request:Request):
 assert_project_access(request,project_id);
 url=os.getenv('AI_GEL_DATABASE_URL')
 if not url:raise HTTPException(503,'AI_GEL_DATABASE_URL is not configured')
 with connect(url) as c:return {'items':[dict(zip(['id','job_id','kind','point_mm','normal','payload','created_at'],r)) for r in c.execute('SELECT id,job_id,kind,point_mm,normal,payload,created_at FROM engineering_annotations WHERE project_id=%s ORDER BY created_at',(project_id,)).fetchall()]}
from ai_gel.auth import gate
app.middleware('http')(gate)
try:
    from ai_gel import config as _cfg
    from ai_gel.core.http_shields import install_shields
    _shields = install_shields(app, _cfg.security())
    print("AI-GEL: http shields:", _shields)
except Exception as e:
    print("AI-GEL: http shields skipped:", e)
from ai_gel.tools.manufacturing import slice_cura
@app.get('/v1/jobs/compare/{left_id}/{right_id}')
def compare_jobs(left_id:str,right_id:str):
 # Uses persisted result files so comparisons survive API process restarts.
 def load(i):
  p=artifact_path(i,'result.json');return json.loads(p.read_text())['metrics']
 try:
  a,b=load(left_id),load(right_id);keys=sorted(set(a)|set(b));return {'left':left_id,'right':right_id,'metrics':[{'metric':k,'left':a.get(k),'right':b.get(k),'delta':(b[k]-a[k] if isinstance(a.get(k),(int,float)) and isinstance(b.get(k),(int,float)) else None)} for k in keys]}
 except FileNotFoundError:raise HTTPException(404,'One or both persisted job results not found')
class SliceIn(BaseModel): stl_path:str; profile_path:str; output_name:str=Field(default='model.gcode',pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$')
@app.post('/v1/tools/manufacturing/slice')
def slice_model(x:SliceIn):
 try:
  stl=job_file(x.stl_path); profile=job_file(x.profile_path);out=stl.parent/x.output_name
  return slice_cura(stl,profile,out)
 except Exception as e:raise HTTPException(422,str(e))
class TokenIn(BaseModel): name:str; role:str=Field(pattern='^(viewer|engineer|admin)$')
@app.post('/v1/admin/tokens')
def create_token(x:TokenIn,request:Request):
 if getattr(request.state,'role',None)!='admin':raise HTTPException(403,'Admin role required')
 import secrets
 token='agel_'+secrets.token_urlsafe(32);i=str(uuid.uuid4());url=os.getenv('AI_GEL_DATABASE_URL')
 if not url:raise HTTPException(503,'AI_GEL_DATABASE_URL is not configured')
 with connect(url) as c:c.execute('INSERT INTO api_tokens(id,name,token_hash,role) VALUES(%s,%s,%s,%s)',(i,x.name,__import__('ai_gel.auth',fromlist=['digest']).digest(token),x.role))
 return {'id':i,'token':token,'warning':'Store this token now; it is never returned again.'}

from fastapi.responses import PlainTextResponse
from ai_gel.cae.results import mesh_to_vtk
@app.get('/metrics',response_class=PlainTextResponse)
def metrics(): return metrics_render()
@app.post('/v1/cae/jobs/{job_id}/vtk')
def vtk_export(job_id:str):
 try: return mesh_to_vtk((ROOT/job_id).resolve())
 except FileNotFoundError as e: raise HTTPException(404,str(e))

class PrinterProfileIn(BaseModel): name:str; engine:str='cura'; profile_path:str; metadata:dict={}
@app.post('/v1/manufacturing/profiles')
def create_printer_profile(x:PrinterProfileIn,request:Request):
 if getattr(request.state,'role',None) not in (None,'admin'): raise HTTPException(403,'Admin role required')
 i=str(uuid.uuid4())
 with connect(os.environ['AI_GEL_DATABASE_URL']) as c:c.execute('INSERT INTO printer_profiles(id,name,engine,profile_path,metadata) VALUES(%s,%s,%s,%s,%s)',(i,x.name,x.engine,x.profile_path,json.dumps(x.metadata)))
 return {'id':i}
@app.get('/v1/manufacturing/profiles')
def list_printer_profiles():
 with connect(os.environ['AI_GEL_DATABASE_URL']) as c:return {'items':[dict(zip(['id','name','engine','profile_path','metadata','created_at'],r)) for r in c.execute('SELECT id,name,engine,profile_path,metadata,created_at FROM printer_profiles ORDER BY name').fetchall()]}
class AgentConsultIn(BaseModel):
 brief:str=Field(min_length=10); project_id:str|None=None; provider_id:str|None=None; model:str|None=None
@app.post('/v1/agent/consult')
def agent_consult(x:AgentConsultIn):
 """RAG-grounded engineering consultation; returns sources separately from model text."""
 try:
  precedents=EngineeringMemory().retrieve(x.brief,limit=6) if os.getenv('AI_GEL_DATABASE_URL') else []
  context='\n'.join(f"- [{p['node_type']}] {p['name']}: {p['description']} (similarity {p['similarity']:.3f})" for p in precedents)
  prompt=("You are AI-GEL's engineering copilot. Provide a concise, safe next-step plan. "
          "Separate assumptions, required clarification, proposed CAD changes, required calculations, and DFM risks. "
          "Never claim a simulation was run unless stated below.\nUser brief:\n"+x.brief+"\nRelevant prior engineering records:\n"+(context or 'No validated precedent found.'))
  reply=ProviderService().chat([{'role':'user','content':prompt}],x.provider_id,x.model)
  return {'answer':reply,'precedents':precedents,'rag_status':'semantic+ontology' if precedents else 'no precedents'}
 except Exception as e:raise HTTPException(502,str(e))
