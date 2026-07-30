from __future__ import annotations
from pydantic import BaseModel, Field

class Material(BaseModel):
    name: str = "PLA"
    young_modulus_mpa: float = Field(gt=0)
    poisson_ratio: float = Field(gt=-0.99, lt=0.5)
    density_kg_m3: float = Field(default=1240, gt=0)
    yield_strength_mpa: float | None = Field(default=None, gt=0)

class FixedSupport(BaseModel):
    name: str
    axis: str = Field(pattern="^[xyz]$")
    value_mm: float
    tolerance_mm: float = Field(default=0.15, gt=0)

class ForceLoad(BaseModel):
    name: str
    axis: str = Field(pattern="^[xyz]$")
    value_mm: float
    force_n: float
    tolerance_mm: float = Field(default=0.15, gt=0)

class StaticAnalysisRequest(BaseModel):
    stl_path: str = Field(description="Absolute or job-relative STL path")
    material: Material
    fixed_supports: list[FixedSupport] = Field(min_length=1)
    forces: list[ForceLoad] = Field(min_length=1)
    mesh_size_mm: float = Field(default=2.0, gt=0)
    safety_factor_target: float = Field(default=1.5, gt=0)
