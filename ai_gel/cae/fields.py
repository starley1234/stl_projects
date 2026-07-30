"""Real 2D EM field solvers (per-unit-depth), scipy sparse FDM.

electrostatics:  ∇²V = 0 in the dielectric, V fixed on conductor regions,
                 outer boundary V=0. E = -∇V.
magnetostatics:  ∇²A_z = -μJ_z, A=0 on the outer boundary. B = (∂A/∂y, -∂A/∂x).

Both validate numerically against canonical analytic solutions
(plate capacitor / single wire) — see tests/test_sim.py. The single-wire case
also self-reports its deviation from Biot–Savart in the result metrics.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from ai_gel.cae.sim_schemas import EmRequest
from ai_gel.cae.vtkio import write_structured_points_vtk

EPS0 = 8.8541878128e-12
MU0 = 4e-7 * np.pi


def em_cases_description() -> dict:
    return {
        "electrostatics": {
            "description": "2D Пуассон/Лаплас: проводники (rect|disk) с заданным потенциалом, диэлектрик eps_r; поле E, энергия, ёмкость/м.",
            "required": {"domain_mm": "[Lx,Ly]", "conductors": "[{shape,x0,y0,x1,y1|r,voltage}] (>=2 разных потенциала)"},
            "optional": {"grid": "[nx,ny] ≤300", "eps_r": 1.0, "probes": "[{x,y}]"},
        },
        "magnetostatics": {
            "description": "2D магнитостатика A_z: провода (wire, i_a) и обмоточные окна (rect, j_a_mm2), среда mu_r; поле B, проверка по Био–Савару для одиночного провода.",
            "required": {"domain_mm": "[Lx,Ly]", "currents": "[{shape:'wire',x,y,i_a}|{shape:'rect',x0,y0,x1,y1,j_a_mm2}]"},
            "optional": {"grid": "[nx,ny] ≤300", "mu_r": 1.0, "probes": "[{x,y}]"},
        },
    }


# --------------------------------------------------------------------- solver core

def _poisson_solve(fixed: np.ndarray, values: np.ndarray, rhs: np.ndarray,
                   dx: float, dy: float) -> np.ndarray:
    """Solve the 5-point Poisson problem ∇²u = rhs with Dirichlet `fixed`/`values`.

    fixed/values/rhs are (ny,nx) arrays; returns the full solution array.
    Vectorized COO assembly — no per-row Python loop.
    """
    ny, nx = fixed.shape
    unknown = ~fixed
    k = np.flatnonzero(unknown.ravel())
    K = len(k)
    if K == 0:
        return values.copy()
    maprow = -np.ones(ny * nx, dtype=np.int64)
    maprow[k] = np.arange(K)
    inv_x2, inv_y2 = 1.0 / dx**2, 1.0 / dy**2

    rows, cols, data = [], [], []
    b = rhs.ravel()[k].astype(float)
    diag = -(2.0 * inv_x2 + 2.0 * inv_y2) * np.ones(K)
    rows.append(np.arange(K)); cols.append(np.arange(K)); data.append(diag)

    for step, coeff in ((1, inv_x2), (-1, inv_x2), (nx, inv_y2), (-nx, inv_y2)):
        kn = k + step
        is_unknown = unknown.ravel()[kn]
        if is_unknown.any():
            rows.append(np.arange(K)[is_unknown])
            cols.append(maprow[kn[is_unknown]])
            data.append(np.full(int(is_unknown.sum()), coeff))
        if (~is_unknown).any():
            b[~is_unknown] -= coeff * values.ravel()[kn[~is_unknown]]

    A = coo_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))), shape=(K, K)).tocsr()
    u = spsolve(A, b)
    out = values.copy()
    out.ravel()[k] = u
    return out


def _region_mask(c, xm: np.ndarray, ym: np.ndarray) -> np.ndarray:
    mm = 1e-3
    if c.shape == "rect":
        return (xm >= c.x0 * mm) & (xm <= c.x1 * mm) & (ym >= c.y0 * mm) & (ym <= c.y1 * mm)
    return (xm - c.x0 * mm)**2 + (ym - c.y0 * mm)**2 <= (c.r * mm)**2


def _probe_rows(field2d: np.ndarray, probes, dx_mm: float, dy_mm: float, nx: int, ny: int, fn):
    out = []
    for p in probes[:32]:
        ix = min(max(int(round(p.x / dx_mm)), 0), nx - 1)
        iy = min(max(int(round(p.y / dy_mm)), 0), ny - 1)
        out.append({"x_mm": ix * dx_mm, "y_mm": iy * dy_mm, **fn(iy, ix)})
    return out


def solve_em(req: EmRequest, job_dir: Path) -> dict:
    Lx, Ly = (req.domain_mm[0] * 1e-3, req.domain_mm[1] * 1e-3)
    nx, ny = int(req.grid[0]), int(req.grid[1])
    dx, dy = Lx / (nx - 1), Ly / (ny - 1)
    yy, xx = np.mgrid[0:ny, 0:nx]
    xm, ym = xx * dx, yy * dy

    fixed = np.zeros((ny, nx), dtype=bool)
    fixed[0, :] = fixed[-1, :] = fixed[:, 0] = fixed[:, -1] = True  # outer frame = 0
    values = np.zeros((ny, nx), dtype=float)

    vectors: dict[str, np.ndarray] = {}
    scalars: dict[str, np.ndarray] = {}
    metrics: dict[str, float | str] = {"mode": req.mode, "solver": "scipy-fdm-5pt",
                                       "grid": f"{nx}x{ny}", "unknowns": 0}
    b = np.zeros((ny, nx), dtype=float)

    if req.mode == "electrostatics":
        eps = EPS0 * req.eps_r
        conductor_mask = np.zeros((ny, nx), dtype=bool)
        for c in req.conductors:
            m = _region_mask(c, xm, ym)
            fixed |= m
            conductor_mask |= m
            values = np.where(m, c.voltage, values)
        V = _poisson_solve(fixed, values, b, dx, dy)
        gy, gx = np.gradient(V, dy, dx)
        Ex, Ey = -gx, -gy
        Emag = np.hypot(Ex, Ey)
        Emag_free = np.where(conductor_mask, 0.0, Emag)
        U = 0.5 * eps * float(np.sum(Emag_free**2)) * dx * dy       # J per metre depth
        volts = sorted({c.voltage for c in req.conductors})
        metrics.update({
            "max_E_V_m": float(Emag_free.max()),
            "energy_J_per_m": U,
            "min_potential_V": float(volts[0]), "max_potential_V": float(volts[-1]),
        })
        if len(volts) == 2 and volts[1] > volts[0]:
            dV = volts[1] - volts[0]
            metrics["capacitance_pF_per_m"] = 2 * U / dV**2 * 1e12
        probes = _probe_rows(V, req.probes, dx * 1e3, dy * 1e3, nx, ny,
                             lambda iy, ix: {"V": float(V[iy, ix]),
                                             "E_V_m": float(Emag[iy, ix])})
        scalars["V"] = V.ravel()
        vectors["E"] = np.stack([np.where(conductor_mask, 0, Ex).ravel(),
                                 np.where(conductor_mask, 0, Ey).ravel(),
                                 np.zeros(nx * ny)], axis=1)
    else:  # magnetostatics
        mu = MU0 * req.mu_r
        mm = 1e-3
        J = np.zeros((ny, nx), dtype=float)                          # A/m²
        for c in req.currents:
            if c.shape == "wire":
                ix = min(max(int(round((c.x * mm) / dx)), 1), nx - 2)
                iy = min(max(int(round((c.y * mm) / dy)), 1), ny - 2)
                J[iy, ix] += c.i_a / (dx * dy)                       # whole current into one cell
            else:
                m = (xm >= c.x0 * mm) & (xm < c.x1 * mm) & (ym >= c.y0 * mm) & (ym < c.y1 * mm)
                J[m] += c.j_a_mm2 * 1e6
        b = -mu * J
        A = _poisson_solve(fixed, values, b, dx, dy)                 # boundary A=0 via fixed/values
        gy, gx = np.gradient(A, dy, dx)
        Bx, By = gy, -gx
        Bmag = np.hypot(Bx, By)
        metrics.update({
            "max_B_mT": float(Bmag.max()) * 1e3,
            "total_current_A": float(np.sum(J) * dx * dy),
        })
        # Canonical self-check: field of a single straight wire vs Biot–Savart.
        if len(req.currents) == 1 and req.currents[0].shape == "wire":
            c0 = req.currents[0]
            pc = np.array([c0.x * mm, c0.y * mm])
            rgrid = np.hypot(xm - pc[0], ym - pc[1])
            inr = rgrid[rgrid > 0.4 * min(Lx, Ly) / 2]
            inner = (rgrid > 3 * max(dx, dy)) & (rgrid < 0.35 * min(Lx, Ly))
            if inner.any():
                Bth = mu * abs(c0.i_a) / (2 * np.pi * rgrid[inner])
                err = float(np.mean(np.abs(Bmag[inner] - Bth)) / np.mean(Bth) * 100)
                metrics["biot_savart_mean_err_pct"] = round(err, 2)
        probes = _probe_rows(A, req.probes, dx * 1e3, dy * 1e3, nx, ny,
                             lambda iy, ix: {"B_mT": float(Bmag[iy, ix]) * 1e3,
                                             "Bx_T": float(Bx[iy, ix]), "By_T": float(By[iy, ix])})
        scalars["A_Wb_per_m"] = A.ravel()
        vectors["B"] = np.stack([Bx.ravel(), By.ravel(), np.zeros(nx * ny)], axis=1)

    metrics["unknowns"] = int(np.count_nonzero(~fixed)) - (2 * nx + 2 * ny - 4)
    vtk = job_dir / "field.vtk"
    write_structured_points_vtk(vtk, (nx, ny, 1), (dx * 1e3, dy * 1e3, 1.0),
                                scalars={k: v for k, v in scalars.items()},
                                vectors=vectors)
    result = {"name": req.name, "kind": "sim_em", "state": "succeeded",
              "metrics": {**metrics, "probes": probes},
              "artifacts": [{"kind": "vtk", "path": f"{job_dir.name}/field.vtk", "mime": "model/vnd.vtk"}]}
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    result["job_id"] = job_dir.name
    return result
