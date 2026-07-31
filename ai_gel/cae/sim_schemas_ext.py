"""Request contracts for the extended built-in simulators (thermal, coil, 3D flow)."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------- thermal 2D

class HeatSource(BaseModel):
    """Volumetric heat source region (per unit depth), rect or disk, mm."""
    name: str = Field(default="source", max_length=60)
    shape: str = Field(default="rect", pattern="^(rect|disk)$")
    x0: float | None = None
    y0: float | None = None
    x1: float | None = None
    y1: float | None = None
    r: float | None = None
    power_w: float = Field(gt=0, le=1e6)      # W per metre depth

    @model_validator(mode="after")
    def _shape_ok(self):
        if self.shape == "rect":
            if None in (self.x0, self.y0, self.x1, self.y1) or self.x1 <= self.x0 or self.y1 <= self.y0:
                raise ValueError("rect source requires x0,y0,x1,y1 with x1>x0, y1>y0")
        elif self.x0 is None or self.y0 is None or not self.r or self.r <= 0:
            raise ValueError("disk source requires x0 (cx), y0 (cy) and r>0")
        return self


class FixedTemp(BaseModel):
    """Region held at a fixed temperature (isothermal body/contact), mm/°C."""
    name: str = Field(default="fixed", max_length=60)
    shape: str = Field(default="rect", pattern="^(rect|disk)$")
    x0: float | None = None
    y0: float | None = None
    x1: float | None = None
    y1: float | None = None
    r: float | None = None
    t_c: float = Field(ge=-273.15, le=4000)

    @model_validator(mode="after")
    def _shape_ok(self):
        if self.shape == "rect":
            if None in (self.x0, self.y0, self.x1, self.y1) or self.x1 <= self.x0 or self.y1 <= self.y0:
                raise ValueError("rect fixed region requires x0,y0,x1,y1 with x1>x0, y1>y0")
        elif self.x0 is None or self.y0 is None or not self.r or self.r <= 0:
            raise ValueError("disk fixed region requires x0 (cx), y0 (cy) and r>0")
        return self


class ThermalBoundary(BaseModel):
    """Outer frame condition (fixed regions may still impose their own T)."""
    mode: str = Field(default="convection", pattern="^(convection|adiabatic|isothermal)$")
    h_w_m2k: float = Field(default=10.0, gt=0, le=1e5)     # convection coefficient
    t_ambient_c: float = Field(default=25.0, ge=-273.15, le=4000)     # ambient / isothermal value


class ThermalRequest(BaseModel):
    """2D steady heat conduction on a rectangular domain (per-unit-depth).

    Verified against exact 1D solutions (heated plate T_max = q·L²/8k, linear
    conduction flux) and an absolute energy-balance check reported in metrics.
    """
    case: str = Field(default="plate", pattern="^plate$")
    name: str = Field(default="thermal problem", max_length=120)
    domain_mm: list[float] = Field(min_length=2, max_length=2)  # [Lx, Ly]
    grid: list[int] = Field(default=[81, 81], min_length=2, max_length=2)
    material: str = Field(default="aluminum",
                          pattern="^(aluminum|copper|steel_carbon|abs|pla|petg|air|water|custom)$")
    k_w_mk: float | None = Field(default=None, gt=0.001, le=2000)   # custom conductivity
    sources: list[HeatSource] = Field(default_factory=list, max_length=24)
    fixed: list[FixedTemp] = Field(default_factory=list, max_length=24)
    boundary: ThermalBoundary = Field(default_factory=ThermalBoundary)
    probes: list[dict] = Field(default_factory=list, max_length=32)

    @field_validator("grid")
    @classmethod
    def _grid_bounds(cls, v):
        nx, ny = int(v[0]), int(v[1])
        if not (9 <= nx <= 300 and 9 <= ny <= 300):
            raise ValueError("grid dims must be within 9..300")
        return [nx, ny]

    @model_validator(mode="after")
    def _need_energy_path(self):
        if self.material == "custom" and self.k_w_mk is None:
            raise ValueError("custom material needs k_w_mk")
        has_sink = bool(self.fixed) or self.boundary.mode in ("convection", "isothermal")
        if self.sources and not has_sink:
            raise ValueError("heat sources without any sink (fixed region or convective/isothermal boundary) have no steady state")
        if not self.sources and not self.fixed:
            raise ValueError("nothing drives the problem: give sources and/or fixed regions")
        return self


# ---------------------------------------------------------------- coil

class CoilRequest(BaseModel):
    """Air-core single-layer cylindrical coil inductance.

    Two independent methods, computed every call and cross-reported:
    Grover filament model (self + mutual of N circular filaments) and the
    empirical Wheeler formula; deviation between them is a metric, not hidden.
    """
    case: str = Field(default="coil", pattern="^coil$")
    name: str = Field(default="coil", max_length=120)
    turns: int = Field(ge=1, le=100000)
    radius_mm: float = Field(gt=0.5, le=2000)          # mean winding radius
    length_mm: float = Field(gt=0.1, le=10000)         # winding length
    wire_diameter_mm: float = Field(gt=0.01, le=50)
    current_a: float = Field(default=1.0, gt=0, le=1e5)

    @model_validator(mode="after")
    def _packing_ok(self):
        if self.wire_diameter_mm > self.length_mm / self.turns:
            raise ValueError(f"wire does not fit: {self.turns} turns of "
                             f"{self.wire_diameter_mm} mm need length >= "
                             f"{self.turns * self.wire_diameter_mm:.1f} mm")
        return self


# ---------------------------------------------------------------- coax (GetDP FEM)

class CoaxRequest(BaseModel):
    """Coaxial cable per-unit-length L and C — real FEM via gmsh+GetDP when the
    binaries are installed, always cross-checked against the exact analytic
    formulas L'=μ/2π·ln(b/a), C'=2πε/ln(b/a). Without GetDP the analytic
    values are returned with solver='analytic' and adapter_status='not run'.
    """
    case: str = Field(default="coax", pattern="^coax$")
    name: str = Field(default="coaxial cable", max_length=120)
    a_mm: float = Field(gt=0.05, le=500)      # inner conductor radius
    b_mm: float = Field(gt=0.1, le=2000)      # outer conductor inner radius
    eps_r: float = Field(default=1.0, gt=0.9, le=1000)   # dielectric (1=air, 2.3=PE, 4.3=FR4-ish)
    mu_r: float = Field(default=1.0, gt=0.9, le=10000)

    @model_validator(mode="after")
    def _geom_ok(self):
        if self.b_mm <= self.a_mm * 1.05:
            raise ValueError("b_mm must exceed a_mm by at least 5% (FEM needs a visible dielectric)")
        return self


# ---------------------------------------------------------------- 3D flow (OpenFOAM)

class Flow3DRequest(BaseModel):
    """3D OpenFOAM cases. case='duct3d': rectangular duct, blockMesh+icoFoam,
    verified against the exact rectangular-duct series solution.
    case='stl_external': wind tunnel around a workspace STL
    (blockMesh→snappyHexMesh→simpleFoam), drag coefficient reported as
    *indicative* unless reference_cd is supplied for honest comparison."""
    case: str = Field(pattern="^(duct3d|stl_external)$")
    name: str = Field(default="3d flow", max_length=120)
    # duct3d geometry (mm) + mean velocity
    width_mm: float = Field(default=20.0, gt=1, le=2000)    # full width (z)
    depth_mm: float = Field(default=10.0, gt=1, le=2000)    # full height (y), smaller or equal
    length_mm: float = Field(default=100.0, gt=5, le=100000)
    # stl_external
    stl_path: str | None = Field(default=None, max_length=300)
    domain_scale: float = Field(default=6.0, gt=2, le=50)   # tunnel box = scale × bbox diag
    reference_cd: float | None = Field(default=None, gt=0, le=10)
    # shared
    mean_velocity_m_s: float = Field(gt=1e-4, le=100)
    fluid: str = Field(default="water", pattern="^(air|water|oil_iso32|glycol40|custom)$")
    custom_density_kg_m3: float | None = Field(default=None, gt=0.1, le=30000)
    custom_viscosity_pa_s: float | None = Field(default=None, gt=1e-7, le=100)
    max_cells: int = Field(default=120000, ge=2000, le=400000)

    @model_validator(mode="after")
    def _case_ok(self):
        if self.fluid == "custom" and not (self.custom_density_kg_m3 and self.custom_viscosity_pa_s):
            raise ValueError("custom fluid needs custom_density_kg_m3 and custom_viscosity_pa_s")
        if self.case == "stl_external" and not self.stl_path:
            raise ValueError("stl_external needs stl_path inside the workspace")
        if self.depth_mm > self.width_mm:
            self.width_mm, self.depth_mm = self.depth_mm, self.width_mm
        return self
