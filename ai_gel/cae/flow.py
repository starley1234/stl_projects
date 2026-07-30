"""Channel (plane duct) flow — real developed-flow physics.

internal solver: exact plane Poiseuille for laminar flow (Δp/L = 12μV/H²,
parabola u(y)), Blasius friction + 1/7 profile for turbulent; Reynolds-based
regime detection, Darcy friction, entrance length, wall shear, warnings.
Validated against the governing equations in tests/test_sim.py.

solver='openfoam': full FV case (blockMesh→icoFoam→foamToVTK), self-verified
against the same theory (vmax/Δp deviation reported in metrics).
"""
from __future__ import annotations

import base64, json
from pathlib import Path

import numpy as np

from ai_gel.cae.sim_schemas import FlowRequest
from ai_gel.cae.vtkio import write_structured_points_vtk

FLUIDS: dict[str, dict[str, float]] = {
    "air":       {"rho": 1.225, "mu": 1.81e-5},
    "water":     {"rho": 998.0, "mu": 1.002e-3},
    "oil_iso32": {"rho": 875.0, "mu": 0.0285},     # ~32 cSt at reference temp
    "glycol40":  {"rho": 1060.0, "mu": 3.5e-3},    # 40% propylene-glycol mix
}


def flow_cases_description() -> dict:
    return {
        "channel": {
            "description": "Развитое течение в плоском канале: Re, режим, Δp, профиль u(y), τ_wall, длина начального участка; опционально — полный расчёт OpenFOAM (icoFoam) с самопроверкой по теории.",
            "required": {"height_mm": ">0", "length_mm": ">0",
                         "one of": ["mean_velocity_m_s", "flow_rate_l_min"]},
            "optional": {"width_mm": 50, "fluid": list(FLUIDS) + ["custom"],
                         "solver": ["auto", "internal", "openfoam"]},
            "fluids": FLUIDS,
        },
    }


def _profile_svg(vmax: float, H_mm: float, regime: str, samples: int = 60) -> str:
    """Velocity profile as a small inline SVG (viewer + PDF friendly)."""
    ys = np.linspace(0, H_mm, samples)
    us = vmax * (1.0 - (2 * (ys / H_mm) - 1) ** 2) if regime == "laminar" \
        else vmax * np.clip(1.0 - np.abs(2 * (ys / H_mm) - 1), 0, None) ** (1 / 7)
    W, Hh, pad = 280, 170, 34
    sx = lambda v: pad + (W - 2 * pad) * v / vmax
    sy = lambda y: Hh - pad - (Hh - 2 * pad) * y / H_mm
    pts = " ".join(f"{sx(u):.1f},{sy(y):.1f}" for u, y in zip(us, ys))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{Hh}" '
            f'font-family="monospace" font-size="11">'
            f'<rect width="{W}" height="{Hh}" fill="#0d1117"/>'
            f'<line x1="{pad}" y1="{Hh-pad}" x2="{W-pad}" y2="{Hh-pad}" stroke="#8b949e"/>'
            f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{Hh-pad}" stroke="#8b949e"/>'
            f'<text x="{pad}" y="{Hh-pad+16}" fill="#8b949e">0</text>'
            f'<text x="{W-pad-70}" y="{Hh-pad+16}" fill="#8b949e">u={vmax:.3g} м/с</text>'
            f'<text x="4" y="{pad+4}" fill="#8b949e">y,{H_mm:g}мм</text>'
            f'<text x="4" y="{Hh-pad-6}" fill="#8b949e">0</text>'
            f'<polyline points="{pts}" fill="none" stroke="#4cc2ff" stroke-width="2"/></svg>')


def solve_flow(req: FlowRequest, job_dir: Path) -> dict:
    fl = FLUIDS.get(req.fluid)
    rho = req.custom_density_kg_m3 if req.fluid == "custom" else fl["rho"]
    mu = req.custom_viscosity_pa_s if req.fluid == "custom" else fl["mu"]
    H, L, W = req.height_mm / 1000, req.length_mm / 1000, req.width_mm / 1000
    Dh = 2 * H * W / (H + W)

    if req.mean_velocity_m_s is not None:
        V = req.mean_velocity_m_s
        Q = V * H * W
    else:
        Q = req.flow_rate_l_min / 60000.0
        V = Q / (H * W)

    Re = rho * V * Dh / mu
    warnings: list[str] = []
    if Re < 2300:
        regime = "laminar"
        vmax = 1.5 * V
        dp = 12 * mu * L * V / H**2                       # exact plane Poiseuille
        f_D = 96.0 / Re
        Le = 0.05 * Re * Dh
    else:
        regime = "turbulent" if Re >= 4000 else "transitional"
        if regime == "transitional":
            warnings.append("2300<Re<4000: переходный режим — корреляции грубые, считайте запасом")
        vmax = 1.224 * V                                   # 1/7 power-law mean ratio
        f_D = 0.3164 * Re**-0.25                           # Blasius, Re≲1e5
        if Re > 1e5:
            warnings.append("Re>1e5: корреляция Блазиуса вне диапазона, погрешность f растёт")
        dp = f_D * (L / Dh) * (rho * V**2 / 2)
        Le = 4.4 * Re ** (1 / 6) * Dh
    if regime == "laminar" and L < Le:
        warnings.append(f"L<πх. участка ({Le*1000:.0f} мм): профиль на выходе недоразвит, Δp занижен")
    if req.fluid == "air" and V > 0.3 * 343:
        warnings.append("Скорость>0.3 Mach: сжимаемость газа не учитывается")
    tau_w = dp * Dh / (4 * L)

    # Field dump: vectors u(y) over a channel grid + linear static pressure.
    nx, ny = 21, 41
    yy, xx = np.mgrid[0:ny, 0:nx]
    y_m = yy / (ny - 1) * H
    x_m = xx / (nx - 1) * L
    if regime == "laminar":
        u = vmax * 4 * (y_m / H) * (1 - y_m / H)
    else:
        u = vmax * np.clip(1 - np.abs(2 * y_m / H - 1), 0, None) ** (1 / 7)
    p = dp * (1 - x_m / L)
    write_structured_points_vtk(job_dir / "field.vtk", (nx, ny, 1), (L * 1e3 / (nx - 1), H * 1e3 / (ny - 1), 1.0),
                                scalars={"p_Pa": p.ravel()},
                                vectors={"U": np.stack([u.ravel(), np.zeros(nx * ny), np.zeros(nx * ny)], axis=1)})
    svg = _profile_svg(vmax, H * 1000, "laminar" if regime == "laminar" else "turbulent")
    (job_dir / "profile.svg").write_text(svg, encoding="utf-8")

    metrics: dict = {
        "solver": "internal", "regime": regime,
        "Re_Dh": round(Re, 1), "Dh_mm": round(Dh * 1000, 3),
        "mean_velocity_m_s": round(V, 6), "vmax_m_s": round(float(vmax), 6),
        "flow_rate_l_min": round(Q * 60000, 6),
        "pressure_drop_Pa": round(dp, 4), "pressure_drop_kPa": round(dp / 1000, 6),
        "wall_shear_Pa": round(tau_w, 6), "darcy_friction": round(f_D, 6),
        "entrance_length_mm": round(Le * 1000, 1),
        "fluid": req.fluid, "rho_kg_m3": rho, "mu_Pa_s": mu,
        "warnings": warnings,
    }

    solver_used = req.solver
    if req.solver in ("auto", "openfoam"):
        from ai_gel.cae.openfoam import openfoam_available, run_channel_case
        if openfoam_available():
            try:
                of = run_channel_case(H, L, W, V, rho, mu, job_dir / "openfoam")
                metrics["openfoam"] = of["metrics"]
                if of["metrics"].get("verification_passed"):
                    metrics["solver"] = "openfoam+theory(workflow: blockMesh→icoFoam)"
                else:
                    metrics["solver"] = "internal+openfoam(deviation beyond tolerance, see openfoam.verification)"
                solver_used = "openfoam"
            except Exception as e:
                if req.solver == "openfoam":
                    raise RuntimeError(f"OpenFOAM case failed: {e}") from e
                metrics["openfoam_error"] = str(e)[:300]
        elif req.solver == "openfoam":
            raise RuntimeError("OpenFOAM not available: install openfoam or set AI_GEL_OPENFOAM_BASHRC")

    result = {"name": req.name, "kind": "sim_flow", "state": "succeeded",
              "metrics": metrics,
              "artifacts": [
                  {"kind": "vtk", "path": f"{job_dir.name}/field.vtk", "mime": "model/vnd.vtk"},
                  {"kind": "chart", "path": f"{job_dir.name}/profile.svg", "mime": "image/svg+xml"},
              ]}
    if solver_used == "openfoam":
        vtk_files = [p for p in sorted((job_dir / "openfoam").rglob("*"))
                     if p.suffix.lower() in (".vtk", ".vtu", ".vti", ".vtr", ".vtm")]
        for p in vtk_files[:6]:
            result["artifacts"].append({"kind": "vtk_openfoam",
                                        "path": f"{job_dir.name}/openfoam/{p.relative_to(job_dir/'openfoam')}",
                                        "mime": "model/vnd.vtk"})
        log = job_dir / "openfoam" / "log.icoFoam"
        if log.is_file():
            result["artifacts"].append({"kind": "log", "path": f"{job_dir.name}/openfoam/log.icoFoam", "mime": "text/plain"})
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["job_id"] = job_dir.name
    return result
