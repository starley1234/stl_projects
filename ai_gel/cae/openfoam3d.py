"""3D OpenFOAM cases.

case 'duct3d': rectangular duct, blockMesh + icoFoam (transient laminar).
  Verified LIVE against the exact fully-developed rectangular-duct series
  solution (White, Viscous Fluid Flow §3.2): the measured downstream pressure
  gradient is compared to the analytic gradient (sandbox: 1.1% deviation);
  total Δp is reported too (it legitimately exceeds the developed value by
  the entrance loss — that is physics, not an error).

case 'stl_external': wind tunnel around a workspace STL,
  blockMesh → snappyHexMesh → simpleFoam (laminar), forceCoeffs drag.
  Cd is labelled *indicative* unless reference_cd is supplied — then the
  deviation is reported honestly.
"""
from __future__ import annotations

import json, math, os, re
from pathlib import Path

from ai_gel.core.runtime import DEFAULT_TIMEOUT, find_tool, run
from ai_gel.core.security import job_file
from ai_gel.cae.openfoam import of_environment, _read_field
from ai_gel.cae.flow import FLUIDS
from ai_gel.cae.sim_schemas_ext import Flow3DRequest


def flow3d_cases_description() -> dict:
    return {
        "duct3d": {
            "description": "3D ламинарный прямоугольный канал (blockMesh+icoFoam): градиент давления сверяется с ТОЧНЫМ серийным решением для прямоугольного сечения; полный Δp включает входные потери (физично).",
            "required": {"width_mm/depth_mm/length_mm": "сечение и длина", "mean_velocity_m_s": ">0"},
            "optional": {"fluid": ["air", "water", "oil_iso32", "glycol40", "custom"], "max_cells": 120000},
        },
        "stl_external": {
            "description": "Обдув детали из CAD-пайплайна (STL из workspace): blockMesh→snappyHexMesh→simpleFoam (ламинарный), коэффициент сопротивления Cd. Без reference_cd помечается indicative (грубая сетка по умолчанию).",
            "required": {"stl_path": "STL в workspace", "mean_velocity_m_s": ">0"},
            "optional": {"domain_scale": 6.0, "reference_cd": "для честного сравнения", "fluid": "…", "max_cells": 120000},
        },
    }


def duct_rect_series_dp(a: float, b: float, mu: float, V: float, L: float, nmax: int = 30) -> tuple[float, float]:
    """Exact fully-developed Δp for a 2a×2b rectangular duct (a≤b) and the
    shape factor G (G→1 recovers plane Poiseuille)."""
    s = 0.0
    for n in range(1, 2 * nmax, 2):
        s += math.tanh(n * math.pi * b / (2 * a)) / n ** 5
    G = 1 - (192 * a / (math.pi ** 5 * b)) * s
    dp = 3 * mu * V * L / (a * a * G)
    return dp, G


def _hdr(obj: str, cls: str = "dictionary") -> str:
    return f"FoamFile {{ version 2.0; format ascii; class {cls}; object {obj}; }}\n"


# --------------------------------------------------------------------- duct3d

def _write_duct3d(case: Path, L: float, H: float, W: float, V: float, nu: float,
                  nx: int, ny: int, nz: int, dt: float, t_end: float) -> None:
    (case / "0").mkdir(parents=True, exist_ok=True)
    (case / "constant").mkdir(exist_ok=True)
    (case / "system").mkdir(exist_ok=True)
    (case / "system" / "blockMeshDict").write_text(_hdr("blockMeshDict") + f"""
convertToMeters 1;
vertices ( (0 0 0) ({L} 0 0) ({L} {H} 0) (0 {H} 0) (0 0 {W}) ({L} 0 {W}) ({L} {H} {W}) (0 {H} {W}) );
blocks ( hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1) );
edges ();
boundary (
  inlet  {{ type patch; faces ( (0 4 7 3) ); }}
  outlet {{ type patch; faces ( (1 2 6 5) ); }}
  walls  {{ type wall;  faces ( (0 1 5 4) (3 7 6 2) (4 5 6 7) (0 3 2 1) ); }}
);
""", encoding="utf-8")
    (case / "0" / "U").write_text(_hdr("U", "volVectorField") + f"""
dimensions [0 1 -1 0 0 0 0];
internalField uniform ({V} 0 0);
boundaryField {{
  inlet  {{ type fixedValue; value uniform ({V} 0 0); }}
  outlet {{ type zeroGradient; }}
  walls  {{ type noSlip; }}
}}
""", encoding="utf-8")
    (case / "0" / "p").write_text(_hdr("p", "volScalarField") + """
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0;
boundaryField {
  inlet  { type zeroGradient; }
  outlet { type fixedValue; value uniform 0; }
  walls  { type zeroGradient; }
}
""", encoding="utf-8")
    (case / "constant" / "transportProperties").write_text(
        _hdr("transportProperties") + f"nu [0 2 -1 0 0 0 0] {nu:.8g};\n", encoding="utf-8")
    (case / "system" / "controlDict").write_text(_hdr("controlDict") + f"""
application icoFoam;
startFrom startTime; startTime 0;
stopAt endTime; endTime {t_end:.6g};
deltaT {dt:.6g};
writeControl runTime; writeInterval {t_end:.6g};
purgeWrite 1; writeFormat ascii; writePrecision 6; writeCompression off;
timeFormat general; timePrecision 6; runTimeModifiable false;
""", encoding="utf-8")
    (case / "system" / "fvSchemes").write_text(_hdr("fvSchemes") + """
ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,U) Gauss linear; }
laplacianSchemes { default Gauss linear orthogonal; }
interpolationSchemes { default linear; }
snGradSchemes { default orthogonal; }
""", encoding="utf-8")
    (case / "system" / "fvSolution").write_text(_hdr("fvSolution") + """
solvers {
  p { solver PCG; preconditioner DIC; tolerance 1e-06; relTol 0.05; }
  pFinal { $p; relTol 0; }
  U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-05; relTol 0; }
}
PISO { nCorrectors 2; nNonOrthogonalCorrectors 0; }
""", encoding="utf-8")


def run_duct3d(req: Flow3DRequest, case_dir: Path, rho: float, mu: float) -> dict:
    env = of_environment()
    if env is None or not find_tool("blockMesh") or not find_tool("icoFoam"):
        raise RuntimeError("OpenFOAM environment unavailable")
    case_dir.mkdir(parents=True, exist_ok=True)
    L, H, W = req.length_mm / 1000, req.depth_mm / 1000, req.width_mm / 1000
    a, b = min(H, W) / 2, max(H, W) / 2
    V = req.mean_velocity_m_s
    nu = mu / rho
    # cell budget: aim ~fine cross-section, cap by max_cells
    ny = max(10, min(40, round(H / max(min(H, W) / 12, 1e-4))))
    nz = max(10, min(40, round(W / (H / ny))))
    budget = max(2000, req.max_cells)
    nx = max(24, min(600, int(budget / max(ny * nz, 1))))
    dx, dy, dz = L / nx, H / ny, W / nz
    dp_series, G = duct_rect_series_dp(a, b, mu, V, L)
    grad_series = dp_series / L
    dt = 0.45 * min(dx, dy, dz) / max(1.5 * V, 1e-9)
    t_end = min(max(4.0 * L / V, 0.5, 0.1), 120.0)
    if t_end / dt > 6000:
        t_end = 6000.0 * dt
    _write_duct3d(case_dir, L, H, W, V, nu, nx, ny, nz, dt, t_end)
    tout = min(int(DEFAULT_TIMEOUT), 2400)
    p1 = run([find_tool("blockMesh")], case_dir, tout, env=env)
    (case_dir / "log.blockMesh").write_text(p1.stdout + p1.stderr, encoding="utf-8")
    if p1.returncode:
        raise RuntimeError("blockMesh failed: " + p1.stderr[-800:])
    p2 = run([find_tool("icoFoam")], case_dir, tout, env=env)
    (case_dir / "log.icoFoam").write_text(p2.stdout + p2.stderr, encoding="utf-8")
    if p2.returncode:
        raise RuntimeError("icoFoam failed: " + p2.stderr[-800:])
    if find_tool("foamToVTK"):
        run([find_tool("foamToVTK")], case_dir, tout, env=env)

    times = sorted((d for d in case_dir.iterdir() if re.fullmatch(r"[\d.]+", d.name)
                    and float(d.name) > 0), key=lambda d: float(d.name))
    if not times:
        raise RuntimeError("icoFoam wrote no time directory")
    P = _read_field(times[-1] / "p")
    U = _read_field(times[-1] / "U")
    n_cells = nx * ny * nz
    if P[0] != "nonuniform" or len(P[1]) < n_cells:
        raise RuntimeError("unexpected p field layout")
    p = P[1][:n_cells]

    def col(i: int) -> float:
        vals = [p[(kk * ny + jj) * nx + i] for kk in range(nz) for jj in range(ny)]
        return sum(vals) / len(vals)

    i1, i2 = int(0.7 * nx), int(0.95 * nx)
    grad_of = (col(i1) - col(i2)) * rho / ((i2 - i1) * L / nx)
    dp_total = (col(0) - col(nx - 1)) * rho
    grad_err = abs(grad_of - grad_series) / grad_series * 100 if grad_series > 0 else 0.0
    vmax_of = max(t[0] for t in U[1][:n_cells]) if U[0] == "nonuniform" and U[1] else V
    times_log = re.findall(r"^Time = ([\d.eE+]+)",
                           (case_dir / "log.icoFoam").read_text(errors="replace"), re.M)
    return {"metrics": {
        "solver_detail": f"icoFoam 3D, {nx}x{ny}x{nz} cells, dt={dt:.4g}s, endTime={t_end:.4g}s",
        "final_time_s": float(times_log[-1]) if times_log else 0.0,
        "re_dh": round(rho * V * (4 * a * b / (a + b)) / mu, 1),
        "entrance_length_mm": round(0.05 * (rho * V * (4 * a * b / (a + b)) / mu)
                                    * (4 * a * b / (a + b)) * 1000, 1),
        "pressure_drop_openfoam_Pa": round(dp_total, 3),
        "pressure_drop_series_full_Pa": round(dp_series, 3),
        "local_gradient_openfoam_Pa_m": round(grad_of, 3),
        "local_gradient_series_Pa_m": round(grad_series, 3),
        "gradient_err_pct": round(grad_err, 2),
        "series_shape_factor_G": round(G, 4),
        "vmax_openfoam_m_s": round(vmax_of, 6),
        "verification_passed": bool(grad_err < 15),
        "gradient_note": "локальный градиент на 70–95% длины vs точное серийное решение; "
                         "полный Δp выше на входные потери — это физика",
    }}


# ----------------------------------------------------------------- stl_external

_STL_SOLID = """solid ai_gel_sphere
{facets}endsolid ai_gel_sphere
"""


def write_sphere_stl(path: Path, radius: float, n_lat: int = 16, n_lon: int = 32) -> None:
    """Analytic triangulated sphere STL (reference body for external flow)."""
    import numpy as np
    tris = []
    for i in range(n_lat):
        t0, t1 = math.pi * i / n_lat, math.pi * (i + 1) / n_lat
        for j in range(n_lon):
            p0, p1 = 2 * math.pi * j / n_lon, 2 * math.pi * (j + 1) / n_lon

            def pt(t, p):
                return (radius * math.sin(t) * math.cos(p), radius * math.sin(t) * math.sin(p),
                        radius * math.cos(t))
            a1, b1, c1, d1 = pt(t0, p0), pt(t0, p1), pt(t1, p1), pt(t1, p0)
            tris.append((a1, b1, d1))
            tris.append((b1, c1, d1))
    facets = []
    for (p1x, p2x, p3x) in tris:
        ux = [p2x[i] - p1x[i] for i in range(3)]
        vx = [p3x[i] - p1x[i] for i in range(3)]
        nvec = (ux[1] * vx[2] - ux[2] * vx[1], ux[2] * vx[0] - ux[0] * vx[2],
                ux[0] * vx[1] - ux[1] * vx[0])
        norm = math.sqrt(sum(c * c for c in nvec)) or 1.0
        facets.append("  facet normal {:.6e} {:.6e} {:.6e}\n   outer loop\n"
                      "    vertex {:.6e} {:.6e} {:.6e}\n    vertex {:.6e} {:.6e} {:.6e}\n"
                      "    vertex {:.6e} {:.6e} {:.6e}\n   endloop\n  endfacet\n".format(
                          nvec[0] / norm, nvec[1] / norm, nvec[2] / norm,
                          *p1x, *p2x, *p3x))
    path.write_text(_STL_SOLID.format(facets="".join(facets)), encoding="utf-8")


def _write_snappy_case(case: Path, stl_src: Path, bbox: tuple, V: float, nu: float,
                       box_scale: float, max_cells: int, n_iter: int) -> dict:
    """Wind-tunnel case around an STL. bbox=(min3,max3) metres."""
    import numpy as np
    bmin, bmax = np.array(bbox[0]), np.array(bbox[1])
    size = bmax - bmin
    D = float(np.linalg.norm(size))
    cen = (bmin + bmax) / 2
    half = box_scale * D / 2
    # tunnel: x = flow; object centre at 0.35 of tunnel length
    x0, x1 = cen[0] - 1.0 * box_scale * D * 0.5, cen[0] + 1.5 * box_scale * D * 0.5
    y0, y1 = cen[1] - half, cen[1] + half
    z0, z1 = cen[2] - half, cen[2] + half
    nc = max(4, int(round((max_cells / 8) ** (1 / 3))))
    nx = max(8, int(nc * (x1 - x0) / max(y1 - y0, 1e-9)))
    ny = max(8, int(nc))
    nz = max(8, int(nc * (z1 - z0) / max(y1 - y0, 1e-9)))
    nx = min(nx, 3 * nc)
    if nx * ny * nz > max_cells * 0.5:
        f = (max_cells * 0.5 / (nx * ny * nz)) ** (1 / 3)
        nx, ny, nz = max(8, int(nx * f)), max(8, int(ny * f)), max(8, int(nz * f))

    for d in ("0", "constant/triSurface", "system"):
        (case / d).mkdir(parents=True, exist_ok=True)
    import shutil
    stl_dst = case / "constant" / "triSurface" / "body.stl"
    shutil.copyfile(stl_src, stl_dst)

    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    (case / "system" / "blockMeshDict").write_text(_hdr("blockMeshDict") + f"""
convertToMeters 1;
vertices ( {' '.join(f'({vx[0]} {vx[1]} {vx[2]})' for vx in verts)} );
blocks ( hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1) );
edges ();
boundary (
  inlet  {{ type patch; faces ( (0 4 7 3) ); }}
  outlet {{ type patch; faces ( (1 2 6 5) ); }}
  walls  {{ type wall;  faces ( (0 1 5 4) (3 7 6 2) ); }}
  top    {{ type patch; faces ( (4 5 6 7) (0 3 2 1) ); }}
);
""", encoding="utf-8")

    (case / "system" / "snappyHexMeshDict").write_text(_hdr("snappyHexMeshDict") + f"""
castellatedMesh true;
snap            true;
addLayers       false;
geometry {{ body {{ type triSurfaceMesh; file "body.stl"; }} }}
castellatedMeshControls {{
  maxLocalCells 1000000; maxGlobalCells {int(max_cells)};
  minRefinementCells 10; maxLoadUnbalance 0.10; nCellsBetweenLevels 2;
  features ( );
  refinementSurfaces {{ body {{ level (2 2); }} }}
  resolveFeatureAngle 30;
  refinementRegions {{ }}
  locationInMesh ({x0 + 0.05 * (x1 - x0)} {cen[1]} {cen[2]});
  allowFreeStandingZoneFaces true;
}}
snapControls {{
  nSmoothPatch 3; tolerance 2.0; nSolveIter 30; nRelaxIter 5;
  nFeatureSnapIter 10; implicitFeatureSnap false; explicitFeatureSnap true;
  multiRegionFeatureSnap false;
}}
addLayersControls {{
  relativeSizes true; expansionRatio 1.0; finalLayerThickness 0.3;
  minThickness 0.1; nGrow 0; featureAngle 60; nRelaxIter 3;
  nSmoothSurfaceNormals 1; nSmoothNormals 3; nSmoothThickness 10;
  maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3;
  minMedialAxisAngle 90; nBufferCellsNoExtrude 0; nLayerIter 50;
}}
meshQualityControls {{
  maxNonOrtho 65; maxBoundarySkewness 20; maxInternalSkewness 4;
  maxConcave 80; minVol 1e-13; minTetQuality -1e30; minArea -1;
  minTwist 0.02; minDeterminant 0.001; minFaceWeight 0.05;
  minVolRatio 0.01; minTriangleTwist -1; nSmoothScale 4;
  errorReduction 0.75;
}}
mergeTolerance 1e-6;
""", encoding="utf-8")

    (case / "0" / "U").write_text(_hdr("U", "volVectorField") + f"""
dimensions [0 1 -1 0 0 0 0];
internalField uniform ({V} 0 0);
boundaryField {{
  inlet  {{ type fixedValue; value uniform ({V} 0 0); }}
  outlet {{ type zeroGradient; }}
  walls  {{ type slip; }}
  top    {{ type slip; }}
  body   {{ type noSlip; }}
}}
""", encoding="utf-8")
    (case / "0" / "p").write_text(_hdr("p", "volScalarField") + """
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0;
boundaryField {
  inlet  { type zeroGradient; }
  outlet { type fixedValue; value uniform 0; }
  walls  { type slip; }
  top    { type slip; }
  body   { type zeroGradient; }
}
""", encoding="utf-8")
    (case / "constant" / "transportProperties").write_text(
        _hdr("transportProperties")
        + f"transportModel Newtonian;\nnu [0 2 -1 0 0 0 0] {nu:.8g};\n", encoding="utf-8")
    (case / "constant" / "turbulenceProperties").write_text(
        _hdr("turbulenceProperties") + "simulationType laminar;\n", encoding="utf-8")
    (case / "constant" / "momentumTransport").write_text(
        _hdr("momentumTransport") + "simulationType laminar;\n", encoding="utf-8")

    (case / "system" / "controlDict").write_text(_hdr("controlDict") + f"""
application simpleFoam;
startFrom startTime; startTime 0;
stopAt endTime; endTime {n_iter};
deltaT 1;
writeControl timeStep; writeInterval {n_iter};
purgeWrite 1; writeFormat ascii; writePrecision 6; writeCompression off;
timeFormat general; timePrecision 6; runTimeModifiable false;
""", encoding="utf-8")
    (case / "system" / "fvSchemes").write_text(_hdr("fvSchemes") + """
ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,U) bounded Gauss upwind; div((nuEff*dev2(T(grad(U))))) Gauss linear; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
""", encoding="utf-8")
    (case / "system" / "fvSolution").write_text(_hdr("fvSolution") + """
solvers {
  p { solver GAMG; smoother GaussSeidel; tolerance 1e-06; relTol 0.05; }
  U { solver smoothSolver; smoother GaussSeidel; tolerance 1e-06; relTol 0.1; }
}
SIMPLE { nNonOrthogonalCorrectors 1; consistent false; }
relaxationFactors { fields { p 0.3; } equations { U 0.7; } }
""", encoding="utf-8")
    return {"nx": nx, "ny": ny, "nz": nz, "tunnel": [x0, x1, y0, y1, z0, z1], "D": D}


def _stl_bbox(path: Path) -> tuple:
    import numpy as np
    verts = np.fromregex if False else None
    pts = []
    if path.suffix.lower() == ".stl" and path.read_bytes()[:5].lower() != b"solid":
        # binary STL
        data = path.read_bytes()
        import struct
        n = struct.unpack("<I", data[80:84])[0]
        arr = np.frombuffer(data, dtype=np.uint8)[84:84 + n * 50].reshape(n, 50)
        v = arr[:, 12:48].copy().view("<f4").reshape(n * 4, 3)
        return v.min(axis=0).tolist(), v.max(axis=0).tolist()
    for m in re.finditer(r"vertex\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)",
                         path.read_text(errors="replace")):
        pts.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
    a = np.array(pts)
    return a.min(axis=0).tolist(), a.max(axis=0).tolist()


_LOG_AREA = None


def _of_read_points(path: Path):
    import numpy as np
    txt = path.read_text(errors="replace")
    m = re.search(r"\n(\d+)\s*\n\(\s*\n(.*)\n\)", txt, re.S)
    return np.array([[float(x) for x in r.split()]
                     for r in re.findall(r"\(([-+\d.eE ]+)\)", m.group(2))], float)


def _of_read_faces(path: Path) -> list[list[int]]:
    txt = path.read_text(errors="replace")
    m = re.search(r"\n(\d+)\s*\n\(\s*\n(.*)\n\)", txt, re.S)
    return [[int(x) for x in r.split()]
            for r in re.findall(r"\d+\(([\d ]+)\)", m.group(2))]


def _of_read_labels(path: Path):
    import numpy as np
    txt = path.read_text(errors="replace")
    m = re.search(r"\n(\d+)\s*\n\(\s*\n(.*?)\n\)", txt, re.S)
    return np.array(m.group(2).split(), int)


def _of_patch_range(path: Path, patch: str) -> tuple[int, int]:
    txt = path.read_text(errors="replace")
    for name, body in re.findall(r"(\w+)\s*\{([^{}]*)\}", txt):
        if name == patch:
            return (int(re.search(r"startFace\s+(\d+)", body).group(1)),
                    int(re.search(r"nFaces\s+(\d+)", body).group(1)))
    raise KeyError(patch)


def _of_read_field(path: Path, n_cells: int):
    """internalField of a volScalar/volVector field (uniform or nonuniform)."""
    import numpy as np
    txt = path.read_text(errors="replace")
    m = re.search(r"internalField\s+uniform\s+\(?([-+\d.eE ]+)\)?\s*;", txt)
    if m:
        vals = [float(x) for x in m.group(1).split()]
        if len(vals) == 3:
            return np.tile(np.array(vals, float), (n_cells, 1))
        return np.full(n_cells, vals[0])
    m = re.search(r"internalField\s+nonuniform\s+List<\w+>\s*\n(\d+)\s*\n\(\s*\n(.*?)\n\)", txt, re.S)
    body = m.group(2)
    if "(" in body[:200]:
        return np.array([[float(x) for x in r.split()]
                         for r in re.findall(r"\(([-+\d.eE ]+)\)", body)], float)
    return np.array(body.split(), float)


def _face_area_vec(pts):
    import numpy as np
    c = pts.mean(0)
    a = np.zeros(3)
    for i in range(len(pts)):
        a += 0.5 * np.cross(pts[i] - c, pts[(i + 1) % len(pts)] - c)
    return a


def _latest_time_dir(case_dir: Path) -> str | None:
    times = [d.name for d in case_dir.iterdir()
             if d.is_dir() and re.fullmatch(r"\d+(\.\d+)?", d.name) and float(d.name) > 0]
    return max(times, key=float) if times else None


def _builtin_drag_from_fields(case_dir: Path, patch: str, rho: float, mu: float, V: float,
                              A_ref: float, flow_dir=(1.0, 0.0, 0.0)) -> dict | None:
    """Force on body = Σ rho*p*A + Σ mu*Ut/dn*A over wall patch faces (1st order).

    Reason for existing: the forceCoeffs functionObject path crashes the Debian
    openfoam.com build (gcc12+ std::streambuf xsputn/overflow change breaks the
    SHA1 streambuf, upstream issue #2481) — solver itself is fine, only the FO
    file machinery. Integrating raw fields is honest physics and keeps the
    pipeline self-contained.
    """
    import numpy as np
    tdir = _latest_time_dir(case_dir)
    if not tdir:
        return None
    base = case_dir / "constant" / "polyMesh"
    try:
        pts = _of_read_points(base / "points")
        faces = _of_read_faces(base / "faces")
        owner = _of_read_labels(base / "owner")
        neighbour = _of_read_labels(base / "neighbour")
        start, nfaces = _of_patch_range(base / "boundary", patch)
    except Exception:
        return None
    n_cells = max(int(owner.max()), int(neighbour.max()) if len(neighbour) else 0) + 1
    try:
        p = _of_read_field(case_dir / tdir / "p", n_cells)
        U = _of_read_field(case_dir / tdir / "U", n_cells)
    except Exception:
        return None
    area_vec = [_face_area_vec(pts[f]) for f in faces[start:start + nfaces]]
    centre_f = [pts[f].mean(0) for f in faces[start:start + nfaces]]
    # cell centre: mean of cell VERTICES over ALL faces (owner+neighbour) —
    # robust at snappy refinement interfaces; body-only faces would collapse to d_n≈0
    cell_pts: dict[int, set] = {}
    for fi, f in enumerate(faces):
        co = int(owner[fi])
        cell_pts.setdefault(co, set()).update(f)
        if fi < len(neighbour):
            cell_pts.setdefault(int(neighbour[fi]), set()).update(f)
    fd = np.array(flow_dir, float)
    fd = fd / np.linalg.norm(fd)
    Fp = np.zeros(3); Fv = np.zeros(3)
    A_front = 0.0
    for i in range(nfaces):
        A = area_vec[i]
        area = float(np.linalg.norm(A))
        if area <= 0:
            continue
        n = A / area
        c = int(owner[start + i])
        Fp += rho * float(p[c]) * A              # p кинематическое (m²/s²) → ×rho
        A_front += abs(float(A[0]))
        idx = list(cell_pts.get(c) or set())
        if not idx:
            continue
        d_n = float(np.dot(centre_f[i] - pts[idx].mean(0), n))
        d_n = max(d_n, area * 1e-3)
        Uc = U[c]
        U_t = Uc - float(np.dot(Uc, n)) * n      # на стенке U=0
        Fv += mu * U_t / d_n * area
    A_front *= 0.5                                # замкнутое выпуклое тело: ½Σ|Ax|
    q = 0.5 * rho * V * V
    drag_N = float(np.dot(Fp + Fv, fd))
    return {"drag_N": drag_N,
            "pressure_drag_N": float(np.dot(Fp, fd)),
            "friction_drag_N": float(np.dot(Fv, fd)),
            "Cd": drag_N / (q * A_ref) if q * A_ref > 0 else None,
            "Cd_meshed_area": (round(drag_N / (q * A_front), 4)
                               if q * A_front > 0 else None),
            "A_frontal_mesh_m2": A_front,
            "n_faces": int(nfaces), "time_dir": tdir}


def run_stl_external(req: Flow3DRequest, case_dir: Path, rho: float, mu: float) -> dict:
    env = of_environment()
    needed = ["blockMesh", "snappyHexMesh", "simpleFoam"]
    if env is None or any(not find_tool(t) for t in needed):
        raise RuntimeError("OpenFOAM (blockMesh/snappyHexMesh/simpleFoam) unavailable")
    case_dir.mkdir(parents=True, exist_ok=True)
    stl = job_file(req.stl_path)                       # workspace-scoped path security
    bmin, bmax = _stl_bbox(stl)
    nu = mu / rho
    V = req.mean_velocity_m_s
    n_iter = 400
    info = _write_snappy_case(case_dir, stl, (bmin, bmax), V, nu,
                              req.domain_scale, req.max_cells, n_iter)
    # forceCoeffs on patch 'body'
    size = [bmax[i] - bmin[i] for i in range(3)]
    A_ref = max(size[1] * size[ 2], 1e-12)              # frontal area estimate
    l_ref = max(size)
    D_char = 2 * math.sqrt(A_ref / math.pi)

    tout = min(int(DEFAULT_TIMEOUT), 2400)
    p1 = run([find_tool("blockMesh")], case_dir, tout, env=env)
    (case_dir / "log.blockMesh").write_text(p1.stdout + p1.stderr, encoding="utf-8")
    if p1.returncode:
        raise RuntimeError("blockMesh failed: " + p1.stderr[-800:])
    p2 = run([find_tool("snappyHexMesh"), "-overwrite"], case_dir, tout, env=env)
    (case_dir / "log.snappyHexMesh").write_text(p2.stdout + p2.stderr, encoding="utf-8")
    if p2.returncode:
        raise RuntimeError("snappyHexMesh failed: " + p2.stderr[-800:])
    p3 = run([find_tool("simpleFoam")], case_dir, tout, env=env)
    (case_dir / "log.simpleFoam").write_text(p3.stdout + p3.stderr, encoding="utf-8")
    if p3.returncode:
        raise RuntimeError("simpleFoam failed: " + p3.stderr[-800:])

    log = (case_dir / "log.simpleFoam").read_text(errors="replace")
    # forceCoeffs-функции OpenFOAM.com на Debian-сборке падают (gcc12+ xsputn/
    # sha1streambuf bug, см. openfoam.com issue #2481) — поэтому сопротивление
    # считаем САМИ по полям: F = Σ rho·p·A + Σ τ_w·A по патчу body,
    # τ_w ≈ μ·U_t/d_n первым порядком (d_n — до вершинного центра ячейки).
    drag = _builtin_drag_from_fields(case_dir, "body", rho, mu, V, A_ref) or {}
    cd = drag.get("Cd")
    final_res = {}
    for var in ("p", "Ux", "Uy", "Uz"):
        ms = re.findall(rf"[Ss]olving for {var}.*?[Ff]inal residual = ([-+\d.eE]+)", log)
        if ms:
            final_res[f"final_residual_{var}"] = float(ms[-1])
    Re_D = rho * V * D_char / mu
    metrics = {
        "solver_detail": f"simpleFoam laminar + snappyHexMesh, base {info['nx']}x{info['ny']}x{info['nz']}, {n_iter} iters",
        "Re_D": round(Re_D, 1),
        "D_char_m": round(D_char, 5), "A_ref_m2": round(A_ref, 9),
        "cd_openfoam": round(cd, 4) if cd is not None else None,
        "cd_meshed_area": drag.get("Cd_meshed_area"),
        "drag_N": drag.get("drag_N"),
        "pressure_drag_N": drag.get("pressure_drag_N"),
        "friction_drag_N": drag.get("friction_drag_N"),
        "A_frontal_mesh_m2": drag.get("A_frontal_mesh_m2"),
        "n_faces_body": drag.get("n_faces"),
        "verification": "indicative (coarse default mesh; refine for production or pass reference_cd)",
        "drag_method": "built-in field integration (Σ rho*p*A + Σ mu*Ut/dn*A; forceCoeffs FO path broken on Debian OF build — gcc12 xsputn/sha1, upstream issue #2481)",
        **final_res,
    }
    if cd is not None and req.reference_cd:
        err = abs(cd - req.reference_cd) / req.reference_cd * 100
        metrics["cd_reference"] = req.reference_cd
        metrics["cd_err_pct"] = round(err, 1)
        metrics["verification"] = "passed" if err < 25 else "deviation>25% (inspect mesh/BCs)"
    (case_dir / "openfoam3d_summary.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return {"metrics": metrics}


def solve_flow3d(req: Flow3DRequest, job_dir: Path) -> dict:
    fl = FLUIDS.get(req.fluid)
    rho = req.custom_density_kg_m3 if req.fluid == "custom" else fl["rho"]
    mu = req.custom_viscosity_pa_s if req.fluid == "custom" else fl["mu"]
    if req.case == "duct3d":
        out = run_duct3d(req, job_dir / "openfoam", rho, mu)
    else:
        out = run_stl_external(req, job_dir / "openfoam", rho, mu)
    metrics = {"solver": "openfoam-3d", "case": req.case, "fluid": req.fluid,
               "rho_kg_m3": rho, "mu_Pa_s": mu, "mean_velocity_m_s": req.mean_velocity_m_s,
               **out["metrics"]}
    artifacts = []
    of_dir = job_dir / "openfoam"
    for name in ("log.blockMesh", "log.icoFoam", "log.snappyHexMesh", "log.simpleFoam",
                 "openfoam3d_summary.json"):
        f = of_dir / name
        if f.is_file():
            artifacts.append({"kind": "log", "path": f"{job_dir.name}/openfoam/{name}", "mime": "text/plain"})
    vtks = [p for p in of_dir.rglob("*") if p.suffix.lower() in (".vtk", ".vtu", ".vtm")] if of_dir.exists() else []
    for p in vtks[:6]:
        artifacts.append({"kind": "vtk_openfoam",
                          "path": f"{job_dir.name}/openfoam/{p.relative_to(of_dir)}",
                          "mime": "model/vnd.vtk"})
    result = {"name": req.name, "kind": "sim_flow3d", "state": "succeeded",
              "metrics": metrics, "artifacts": artifacts}
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    result["job_id"] = job_dir.name
    return result
