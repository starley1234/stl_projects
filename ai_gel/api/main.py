from __future__ import annotations
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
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
app = FastAPI(title="AI-GEL", version="0.2.0", description="Open-source autonomous generative engineering lab")
engine=EngineeringEngine(); jobs:dict[str,JobResponse]={}
@app.get('/health')
def health(): return {'status':'ok','tools':{'openscad':bool(find_tool('openscad')),'freecad':bool(find_tool('FreeCADCmd') or find_tool('freecadcmd')),'gmsh':bool(find_tool('gmsh')),'calculix':bool(find_tool('ccx')),'openfoam':bool(find_tool('simpleFoam'))}}
@app.post('/v1/jobs',response_model=JobResponse)
def create_job(request:EngineeringJobRequest):
    inc('cad_jobs'); r=engine.execute(request);jobs[r.id]=r; inc('cad_jobs_succeeded' if r.state.value=='succeeded' else 'cad_jobs_failed'); return r
@app.get('/v1/jobs/{job_id}',response_model=JobResponse)
def get_job(job_id:str):
    if job_id not in jobs: raise HTTPException(404,'Job not found in this API process')
    return jobs[job_id]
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
    # FEA job folder is selected from absolute model path; standalone paths use an isolated run folder.
    import uuid
    d=ROOT/('fea_'+uuid.uuid4().hex[:12]);d.mkdir(parents=True)
    try: return StaticFeaAdapter().execute(request,d)
    except Exception as e: raise HTTPException(422,str(e))
class ProjectIn(BaseModel): name:str; brief:str; metadata:dict={}
class NodeIn(BaseModel): project_id:str; node_type:str; name:str; description:str; properties:dict={}
class SearchIn(BaseModel): query:str; limit:int=Field(default=8,ge=1,le=50)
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
@app.post('/v1/memory/search')
def memory_search(x:SearchIn):
    try:return {'items':EngineeringMemory().retrieve(x.query,x.limit)}
    except Exception as e:raise HTTPException(503,str(e))
class DocumentIn(BaseModel): title:str; text:str=''; sections:list[dict]=[]; filename:str='document'
@app.post('/v1/tools/documents/docx')
def docx(x:DocumentIn):
    p=ROOT/(x.filename+'.docx'); create_docx(p,x.title,x.sections or [{'heading':'Content','text':x.text}]);return {'path':str(p)}
@app.post('/v1/tools/documents/pdf')
def pdf(x:DocumentIn):
    p=ROOT/(x.filename+'.pdf'); create_pdf(p,x.title,x.text);return {'path':str(p)}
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
 try:return {'id':ProviderService().upsert(x.model_dump())}
 except Exception as e:raise HTTPException(422,str(e))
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
class QueueIn(BaseModel): kind:str=Field(pattern='^cad$'); payload:dict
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
from ai_gel.tools.manufacturing import slice_cura
@app.get('/v1/jobs/compare/{left_id}/{right_id}')
def compare_jobs(left_id:str,right_id:str):
 # Uses persisted result files so comparisons survive API process restarts.
 def load(i):
  p=artifact_path(i,'result.json');return json.loads(p.read_text())['metrics']
 try:
  a,b=load(left_id),load(right_id);keys=sorted(set(a)|set(b));return {'left':left_id,'right':right_id,'metrics':[{'metric':k,'left':a.get(k),'right':b.get(k),'delta':(b[k]-a[k] if isinstance(a.get(k),(int,float)) and isinstance(b.get(k),(int,float)) else None)} for k in keys]}
 except FileNotFoundError:raise HTTPException(404,'One or both persisted job results not found')
class SliceIn(BaseModel): stl_path:str; profile_path:str; output_name:str='model.gcode'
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
