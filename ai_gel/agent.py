"""Traceable autonomous engineering controller.
LLMs may propose a plan; this module executes only declared parameter ranges/criteria.
"""
from __future__ import annotations
from pydantic import BaseModel, Field
from ai_gel.core.engine import EngineeringEngine
from ai_gel.core.schemas import EngineeringJobRequest
from ai_gel.memory.store import EngineeringMemory

class TunableParameter(BaseModel):
    name:str
    values:list[float]=Field(min_length=1,max_length=30)
class OptimizationPlan(BaseModel):
    parameter:TunableParameter
    metric:str
    operator:str=Field(pattern='^(<=|>=)$')
    target:float
    max_iterations:int=Field(default=10,ge=1,le=30)
class AutonomousEngineeringAgent:
    def __init__(self): self.engine=EngineeringEngine()
    def retrieve_precedents(self,brief:str,limit:int=8): return EngineeringMemory().retrieve(brief,limit)
    def draft_and_build(self,request:EngineeringJobRequest,project_id:str|None=None):
        result=self.engine.execute(request)
        if project_id and result.state.value=='succeeded':
            memory=EngineeringMemory(); solution=memory.add_node(project_id,'cad_solution',request.name,'Parametric engineering solution',{'job_id':result.id,'metrics':result.metrics})
            for art in result.artifacts:
                a=memory.add_node(project_id,'artifact',art.kind,art.path,{'mime':art.mime}); memory.link(solution,a,'produces')
        return result
    def optimize_geometry(self,request:EngineeringJobRequest,plan:OptimizationPlan,project_id:str|None=None)->dict:
        """Bounded enumerative loop; every attempted design remains auditable."""
        trace=[]
        for value in plan.parameter.values[:plan.max_iterations]:
            candidate=request.model_copy(deep=True);candidate.parameters[plan.parameter.name]=value
            result=self.draft_and_build(candidate,project_id); metric=result.metrics.get(plan.metric)
            passed=result.state.value=='succeeded' and isinstance(metric,(int,float)) and ((metric<=plan.target) if plan.operator=='<=' else (metric>=plan.target))
            trace.append({'value':value,'job_id':result.id,'state':result.state.value,'metric':metric,'passed':passed})
            if passed:return {'status':'constraint_met','selected':trace[-1],'trace':trace}
        return {'status':'iteration_limit_reached','trace':trace}
