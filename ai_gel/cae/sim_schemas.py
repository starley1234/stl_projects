"""Request contracts for the lightweight built-in simulators (EM 2D, channel flow)."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator


class Conductor(BaseModel):
    """Electrode region (electrostatics). Coordinates in mm, voltage in V."""
    name: str = Field(default="conductor", max_length=60)
    shape: str = Field(default="rect", pattern="^(rect|disk)$")
    # rect: x0,y0,x1,y1 ; disk: cx,cy + r
    x0: float | None = None
    y0: float | None = None
    x1: float | None = None
    y1: float | None = None
    r: float | None = None
    voltage: float = 0.0

    @model_validator(mode="after")
    def _shape_ok(self):
        if self.shape == "rect":
            if None in (self.x0, self.y0, self.x1, self.y1):
                raise ValueError("rect conductor requires x0,y0,x1,y1")
            if self.x1 <= self.x0 or self.y1 <= self.y0:
                raise ValueError("rect conductor requires x1>x0 and y1>y0")
        else:
            if self.x0 is None or self.y0 is None or not self.r or self.r <= 0:
                raise ValueError("disk conductor requires x0 (cx), y0 (cy) and r>0")
        return self


class CurrentRegion(BaseModel):
    """Magnetostatic current: point wire (x,y + current) or rect coil window (j_a_mm2)."""
    name: str = Field(default="wire", max_length=60)
    shape: str = Field(default="wire", pattern="^(wire|rect)$")
    x: float | None = None
    y: float | None = None
    i_a: float | None = None          # wire: total current, A (+ = out of plane)
    x0: float | None = None
    y0: float | None = None
    x1: float | None = None
    y1: float | None = None
    j_a_mm2: float | None = None      # rect: current density, A/mm² (+ out of plane)

    @model_validator(mode="after")
    def _shape_ok(self):
        if self.shape == "wire":
            if self.x is None or self.y is None or self.i_a is None:
                raise ValueError("wire requires x, y and i_a")
        else:
            if None in (self.x0, self.y0, self.x1, self.y1) or self.j_a_mm2 is None:
                raise ValueError("rect current region requires x0,y0,x1,y1 and j_a_mm2")
            if self.x1 <= self.x0 or self.y1 <= self.y0:
                raise ValueError("rect region requires x1>x0 and y1>y0")
        return self


class Probe(BaseModel):
    x: float
    y: float


class EmRequest(BaseModel):
    """2D EM problem on a rectangular domain (per-unit-depth)."""
    mode: str = Field(pattern="^(electrostatics|magnetostatics)$")
    name: str = Field(default="em problem", max_length=120)
    domain_mm: list[float] = Field(min_length=2, max_length=2)  # [Lx, Ly]
    grid: list[int] = Field(default=[81, 81], min_length=2, max_length=2)
    eps_r: float = Field(default=1.0, gt=0, le=20000)
    mu_r: float = Field(default=1.0, gt=0, le=100000)
    conductors: list[Conductor] = Field(default_factory=list, max_length=24)
    currents: list[CurrentRegion] = Field(default_factory=list, max_length=48)
    probes: list[Probe] = Field(default_factory=list, max_length=32)

    @field_validator("grid")
    @classmethod
    def _grid_bounds(cls, v):
        nx, ny = int(v[0]), int(v[1])
        if not (9 <= nx <= 300 and 9 <= ny <= 300):
            raise ValueError("grid dims must be within 9..300")
        return [nx, ny]

    @model_validator(mode="after")
    def _sources_present(self):
        if self.mode == "electrostatics" and len({c.voltage for c in self.conductors}) < 2:
            raise ValueError("electrostatics needs at least two conductors at different voltages")
        if self.mode == "magnetostatics" and not self.currents:
            raise ValueError("magnetostatics needs at least one current region")
        return self


class FlowRequest(BaseModel):
    """Straight duct/channel flow (analytic-grade developed flow + optional OpenFOAM FV)."""
    case: str = Field(default="channel", pattern="^channel$")
    name: str = Field(default="channel flow", max_length=120)
    height_mm: float = Field(gt=0.1, le=2000)      # gap between plates
    length_mm: float = Field(gt=1, le=100000)      # duct length
    width_mm: float = Field(default=50.0, gt=1, le=100000)  # span (flow rate calc)
    mean_velocity_m_s: float | None = Field(default=None, gt=0, le=300)
    flow_rate_l_min: float | None = Field(default=None, gt=0, le=100000)
    fluid: str = Field(default="water", pattern="^(air|water|oil_iso32|glycol40|custom)$")
    custom_density_kg_m3: float | None = Field(default=None, gt=0.1, le=30000)
    custom_viscosity_pa_s: float | None = Field(default=None, gt=1e-7, le=100)
    solver: str = Field(default="auto", pattern="^(auto|internal|openfoam)$")

    @model_validator(mode="after")
    def _flow_input(self):
        if self.mean_velocity_m_s is None and self.flow_rate_l_min is None:
            raise ValueError("give mean_velocity_m_s or flow_rate_l_min")
        if self.fluid == "custom" and not (self.custom_density_kg_m3 and self.custom_viscosity_pa_s):
            raise ValueError("custom fluid needs custom_density_kg_m3 and custom_viscosity_pa_s")
        return self
