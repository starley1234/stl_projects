"""2D steady heat conduction (per-unit-depth), scipy sparse FDM.

∇·(k∇T) = -q'''  in the plate; regions: volumetric sources (W per metre
depth) and isothermal bodies; outer frame: convection (Robin,
-k dT/dn = h(T-Ta), first-order), adiabatic, or isothermal. Interior nodes
carry the 5-point Poisson row; boundary nodes carry the BC row.

Verification (tests/test_sim_thermal.py):
  * heated plate, both faces at T0: T_max = q L²/(8k) — exact
  * two-temperature plate: linear profile, flux q = k ΔT/L — exact
  * absolute energy balance reported in every run: source power vs
    convective + isothermal outflow, imbalance in % must be small.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from ai_gel.cae.sim_schemas_ext import ThermalRequest
from ai_gel.cae.vtkio import write_structured_points_vtk
from ai_gel.cae.preview import field_preview

MATERIALS: dict[str, float] = {
    "aluminum": 160.0, "copper": 400.0, "steel_carbon": 50.0,
    "abs": 0.17, "pla": 0.13, "petg": 0.21, "air": 0.026, "water": 0.60,
}


def thermal_cases_description() -> dict:
    return {
        "plate": {
            "description": "2D стационарная теплопроводность: источники тепла (rect|disk, Вт/м), "
                           "изотермические зоны, граница — конвекция (h, T∞) | адиабата | изотерма. "
                           "Оракулы: нагретая пластина T=Δ+qL²/8k, линейный поток; баланс энергии в метриках.",
            "required": {"domain_mm": "[Lx,Ly]", "one of": ["sources[]", "fixed[]"]},
            "optional": {"grid": "[nx,ny] ≤300", "material": list(MATERIALS) + ["custom"],
                         "k_w_mk": "для custom", "boundary": "{mode,h_w_m2k,t_ambient_c}",
                         "probes": "[{x,y}]"},
            "materials_k_w_mk": MATERIALS,
        },
    }


def _mask(x0, y0, x1, y1, r, shape, xm, ym, mm):
    if shape == "rect":
        return (xm >= x0 * mm) & (xm <= x1 * mm) & (ym >= y0 * mm) & (ym <= y1 * mm)
    return (xm - x0 * mm) ** 2 + (ym - y0 * mm) ** 2 <= (r * mm) ** 2


def solve_thermal(req: ThermalRequest, job_dir: Path) -> dict:
    mm = 1e-3
    Lx, Ly = req.domain_mm[0] * mm, req.domain_mm[1] * mm
    nx, ny = int(req.grid[0]), int(req.grid[1])
    dx, dy = Lx / (nx - 1), Ly / (ny - 1)
    k = req.k_w_mk if req.material == "custom" else MATERIALS[req.material]
    bc = req.boundary
    ta = bc.t_ambient_c
    h = bc.h_w_m2k if bc.mode == "convection" else 0.0
    in_x2, in_y2 = 1.0 / dx**2, 1.0 / dy**2

    yy, xx = np.mgrid[0:ny, 0:nx]
    xm, ym = xx * dx, yy * dy

    q = np.zeros((ny, nx), dtype=float)                    # W/m³
    for s in req.sources:
        m = _mask(s.x0, s.y0, s.x1, s.y1, s.r, s.shape, xm, ym, mm)
        ncells = int(m.sum())
        if ncells == 0:
            raise ValueError(f"source '{s.name}' selects no cells (out of domain?)")
        q[m] += s.power_w / (ncells * dx * dy * 1.0)       # per 1 m depth
    fixed = np.zeros((ny, nx), dtype=bool)
    values = np.zeros((ny, nx), dtype=float)
    for f in req.fixed:
        m = _mask(f.x0, f.y0, f.x1, f.y1, f.r, f.shape, xm, ym, mm)
        if not m.any():
            raise ValueError(f"fixed region '{f.name}' selects no cells")
        fixed |= m
        values = np.where(m, f.t_c, values)

    on_border = np.zeros((ny, nx), dtype=bool)
    on_border[0, :] = on_border[-1, :] = on_border[:, 0] = on_border[:, -1] = True

    N = nx * ny
    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    data: list[np.ndarray] = []
    bvec = np.zeros(N)
    idx = np.arange(N).reshape(ny, nx)
    rr = idx
    NEIGHBOURS = ((slice(0, ny), slice(0, nx - 1), 1, in_x2),
                  (slice(0, ny), slice(1, nx), -1, in_x2),
                  (slice(0, ny - 1), slice(0, nx), nx, in_y2),
                  (slice(1, ny), slice(0, nx), -nx, in_y2))

    # ------------------------------------------------ interior Poisson rows
    interior = ~(on_border | fixed)
    r = idx[interior]
    rows.append(r); cols.append(r); data.append(np.full(r.size, -(2 * in_x2 + 2 * in_y2)))
    for (slj, sli, shift, cf) in NEIGHBOURS:
        src = rr[slj, sli].ravel()
        nb = src + shift
        # only links to SOLVED unknowns become matrix entries; links to fixed
        # cells are moved to the rhs just below (no double counting)
        m = interior.ravel()[src] & ~fixed.ravel()[nb]
        rows.append(src[m]); cols.append(nb[m]); data.append(np.full(int(m.sum()), cf))
    bvec[r] = -q[interior] / k
    # neighbours that are fixed Dirichlet cells → their value moves to the rhs
    for (slj, sli, shift, cf) in NEIGHBOURS:
        a = rr[slj, sli].ravel()
        nb = a + shift
        sel = interior.ravel()[a] & fixed.ravel()[nb]
        bvec[a[sel]] -= cf * values.ravel()[nb[sel]]

    # ------------------------------------------------ fixed (Dirichlet) rows
    rf = idx[fixed]
    rows.append(rf); cols.append(rf); data.append(np.ones(rf.size))
    bvec[rf] = values[fixed]

    # ------------------------------------------------ boundary rows (BC)
    bcj, bci = np.nonzero(on_border & ~fixed)
    rb = idx[bcj, bci]
    diag = np.zeros(rb.size)
    rhs = np.zeros(rb.size)
    off_rows, off_cols, off_vals = [], [], []
    for t in range(rb.size):
        j, i = int(bcj[t]), int(bci[t])
        faces = []
        if i == 0:
            faces.append((i, "x", idx[j, i + 1], dx))
        if i == nx - 1:
            faces.append((i, "x", idx[j, i - 1], dx))
        if j == 0:
            faces.append((j, "y", idx[j + 1, i], dy))
        if j == ny - 1:
            faces.append((j, "y", idx[j - 1, i], dy))
        for _, _, nid, d in faces:
            if bc.mode == "convection":
                # k(T_n - T_b)/d = h (T_b - Ta)
                diag[t] += k / d + h
                off_rows.append(rb[t]); off_cols.append(nid); off_vals.append(-k / d)
                rhs[t] += h * ta
            elif bc.mode == "adiabatic":
                # T_b = T_n (zero normal gradient, first order)
                diag[t] += 1.0
                off_rows.append(rb[t]); off_cols.append(nid); off_vals.append(-1.0)
            else:  # isothermal
                diag[t] += 1.0
                rhs[t] += ta
    rows.append(rb); cols.append(rb); data.append(diag)
    bvec[rb] += rhs
    if off_rows:
        rows.append(np.array(off_rows)); cols.append(np.array(off_cols))
        data.append(np.array(off_vals))

    A = coo_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                   shape=(N, N)).tocsr()
    T = spsolve(A, bvec).reshape(ny, nx)

    # ------------------------------------------------------------ verification
    total_q = float(sum(s.power_w for s in req.sources))         # W per metre
    conv_out = 0.0
    if bc.mode == "convection":
        conv_out = h * float((T[0, :] - ta).sum() * dx + (T[-1, :] - ta).sum() * dx
                             + (T[1:-1, 0] - ta).sum() * dy + (T[1:-1, -1] - ta).sum() * dy)
    bnd_out = 0.0
    if bc.mode == "isothermal":
        # outflow = -k ∂T/∂n over each frame edge; second-order one-sided
        # derivative (−3T0+4T1−T2)/2d — first order underestimates a parabolic
        # surface gradient by O(dy)
        dT = np.concatenate([
            (-3 * T[0, :] + 4 * T[1, :] - T[2, :]) / (2 * dy),          # bottom (n=-y)
            -(3 * T[-1, :] - 4 * T[-2, :] + T[-3, :]) / (2 * dy),       # top    (n=+y)
            (-3 * T[1:-1, 0] + 4 * T[1:-1, 1] - T[1:-1, 2]) / (2 * dx), # left   (n=-x)
            -(3 * T[1:-1, -1] - 4 * T[1:-1, -2] + T[1:-1, -3]) / (2 * dx)])  # right (n=+x)
        seg = np.concatenate([np.full(nx, dx), np.full(nx, dx), np.full(ny - 2, dy), np.full(ny - 2, dy)])
        bnd_out = float(k * np.sum(dT * seg))
    fixed_fluxes: dict[str, float] = {}
    for f in req.fixed:
        m = _mask(f.x0, f.y0, f.x1, f.y1, f.r, f.shape, xm, ym, mm)
        flux = 0.0
        for dj, di, d, seg in ((0, 1, dx, dy), (0, -1, dx, dy), (1, 0, dy, dx), (-1, 0, dy, dx)):
            ms = np.roll(m, (dj, di), axis=(0, 1))
            out = m & ~ms
            Tin = T[out]
            Tout = np.roll(T, (dj, di), axis=(0, 1))[out]
            flux += float(np.sum(k * (Tin - Tout) / d * seg))   # W per metre depth
        fixed_fluxes[f.name] = round(flux, 6)
    sink = conv_out + bnd_out + sum(fixed_fluxes.values())
    balance_err = abs(total_q - sink) / max(abs(total_q), 1e-12) * 100 if total_q > 0 else 0.0

    gx, gy = np.gradient(T, dx, dy)
    probes = []
    for p in req.probes[:32]:
        ix = min(max(int(round(float(p.get("x", 0)) / (dx * 1e3))), 0), nx - 1)
        iy = min(max(int(round(float(p.get("y", 0)) / (dy * 1e3))), 0), ny - 1)
        probes.append({"x_mm": ix * dx * 1e3, "y_mm": iy * dy * 1e3, "T_C": float(T[iy, ix])})

    metrics = {
        "solver": "scipy-fdm-5pt+robin(oc)", "grid": f"{nx}x{ny}",
        "material": req.material, "k_w_mk": k,
        "T_max_C": float(T.max()), "T_min_C": float(T.min()),
        "total_source_power_W_per_m": total_q,
        "convective_out_W_per_m": round(conv_out, 6),
        "isothermal_boundary_out_W_per_m": round(bnd_out, 6),
        "fixed_region_fluxes_W_per_m": fixed_fluxes,
        "energy_balance_err_pct": round(balance_err, 3),
        "boundary_mode": bc.mode, "h_w_m2k": h, "t_ambient_c": ta,
        "boundary_note": "грань Робина/адиабаты — первого порядка; изотермические зоны — точные",
        "probes": probes,
    }
    write_structured_points_vtk(job_dir / "field.vtk", (nx, ny, 1),
                                (dx * 1e3, dy * 1e3, 1.0),
                                scalars={"T_C": T.ravel()},
                                vectors={"q": np.stack([(-k * gx).ravel(), (-k * gy).ravel(),
                                                        np.zeros(nx * ny)], axis=1)})
    metrics["field_preview"] = field_preview(T, "T", "°C", dx * 1e3, dy * 1e3)
    result = {"name": req.name, "kind": "sim_thermal", "state": "succeeded",
              "metrics": metrics,
              "artifacts": [{"kind": "vtk", "path": f"{job_dir.name}/field.vtk", "mime": "model/vnd.vtk"}]}
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    result["job_id"] = job_dir.name
    return result
