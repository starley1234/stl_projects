"""MCP stdio server: `python -m ai_gel.mcp.server`.
Expose narrow, auditable tools to any MCP-capable LLM host.
"""
from mcp.server.fastmcp import FastMCP
from ai_gel.core.geometry import inspect_mesh
from ai_gel.core.engine import EngineeringEngine
from ai_gel.core.schemas import EngineeringJobRequest
from ai_gel.memory.store import EngineeringMemory
from ai_gel.cae.calculix import StaticFeaAdapter
from ai_gel.cae.schemas import StaticAnalysisRequest
from ai_gel.core.runtime import ROOT
import uuid
mcp=FastMCP('AI-GEL')
@mcp.tool()
def inspect_stl(path:str)->dict:
    """Measure and validate a STL mesh."""; return inspect_mesh(__import__('pathlib').Path(path))
@mcp.tool()
def build_openscad(name:str,source:str)->dict:
    """Create, render and validate a parametric OpenSCAD design."""; return EngineeringEngine().execute(EngineeringJobRequest(name=name,source=source)).model_dump()
@mcp.tool()
def retrieve_engineering_precedents(query:str,limit:int=8)->list[dict]:
    """Semantic + ontology-aware retrieval from PostgreSQL/pgvector memory."""; return EngineeringMemory().retrieve(query,limit)
@mcp.tool()
def run_static_fea(request:dict)->dict:
    """Run Gmsh→CalculiX linear static FEA from a validated request object."""
    d=ROOT/('fea_'+uuid.uuid4().hex[:12]); d.mkdir(parents=True)
    return StaticFeaAdapter().execute(StaticAnalysisRequest(**request),d)
if __name__=='__main__': mcp.run(transport='stdio')
