from __future__ import annotations
from enum import Enum
from pathlib import Path
from pydantic import BaseModel, Field, field_validator

class CadEngine(str, Enum): openscad = "openscad"; freecad = "freecad"
class AnalysisType(str, Enum): geometry = "geometry"; static = "static"; thermal = "thermal"; cfd = "cfd"; electromagnetic = "electromagnetic"
class JobState(str, Enum): queued="queued"; running="running"; succeeded="succeeded"; failed="failed"

class Constraint(BaseModel):
    name: str
    target: float
    operator: str = Field(pattern="^(<=|>=|==)$")
    unit: str = ""

class EngineeringJobRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    engine: CadEngine = CadEngine.openscad
    source: str = Field(min_length=1, description="OpenSCAD source or FreeCAD Python source")
    parameters: dict[str, float | int | str | bool] = Field(default_factory=dict)
    analyses: list[AnalysisType] = Field(default_factory=lambda: [AnalysisType.geometry])
    constraints: list[Constraint] = Field(default_factory=list)
    max_iterations: int = Field(default=1, ge=1, le=20)
    render_views: bool = Field(default=True, description="Also render front/top/right projections")
    @field_validator("source")
    @classmethod
    def source_size(cls, v: str) -> str:
        if len(v.encode()) > 1_000_000: raise ValueError("Source exceeds 1 MB limit")
        return v

class Artifact(BaseModel):
    kind: str
    path: str
    mime: str

class JobResponse(BaseModel):
    id: str
    name: str
    state: JobState
    message: str = ""
    iterations: int = 0
    metrics: dict[str, float | str | bool] = Field(default_factory=dict)
    artifacts: list[Artifact] = Field(default_factory=list)
