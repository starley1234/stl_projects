"""OpenFOAM-backed fully-developed channel case (blockMesh → icoFoam → foamToVTK).

Honesty contract: the FV result is always compared to plane-Poiseuille theory
(vmax and Δp) and the deviation is reported in metrics — 'verification_passed'
is only true within tolerance. Debian/Ubuntu packaging puts the OF environment
in /usr/share/openfoam/etc/bashrc; override with AI_GEL_OPENFOAM_BASHRC.
"""
from __future__ import annotations

import json, os, re, subprocess
from pathlib import Path

from ai_gel.core.runtime import DEFAULT_TIMEOUT, find_tool, run

_OF_ENV: dict | None = None


def _bashrc_candidates() -> list[str]:
    return [os.getenv("AI_GEL_OPENFOAM_BASHRC", ""), "/usr/share/openfoam/etc/bashrc",
            "/opt/openfoam*/etc/bashrc", "/usr/lib/openfoam/openfoam*/etc/bashrc"]


def of_environment() -> dict | None:
    global _OF_ENV
    if _OF_ENV is not None:
        return _OF_ENV
    import glob
    bashrc = next((p for cand in _bashrc_candidates() for p in glob.glob(cand or "∅") if Path(p).is_file()), None)
    if not bashrc:
        return None
    p = subprocess.run(["bash", "-c", f"source {bashrc} >/dev/null 2>&1; env"],
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return None
    env = dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)
    _OF_ENV = env if env.get("FOAM_ETC") or env.get("WM_PROJECT_DIR") else None
    return _OF_ENV


def openfoam_available() -> bool:
    return bool(find_tool("icoFoam") and find_tool("blockMesh") and of_environment())


def openfoam_status() -> dict:
    if not find_tool("icoFoam"):
        return {"available": False, "reason": "icoFoam binary not found (install openfoam)"}
    if not of_environment():
        return {"available": False, "reason": "bashrc not found; set AI_GEL_OPENFOAM_BASHRC"}
    return {"available": True, "solvers": ["icoFoam (laminar, 2D channel case generator)"],
            "bashrc_env": "captured"}


# ---------------------------------------------------------------------- case files

def _write_case(case: Path, H: float, L: float, D: float, V: float, nu: float,
                nx: int, ny: int, dt: float, t_end: float) -> None:
    (case / "0").mkdir(parents=True, exist_ok=True)
    (case / "constant").mkdir(exist_ok=True)
    (case / "system").mkdir(exist_ok=True)

    block_mesh_dict = f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    location    "system";
    object      blockMeshDict;
}}
convertToMeters 1;
vertices ( (0 0 0) ({L} 0 0) ({L} {H} 0) (0 {H} 0) (0 0 {D}) ({L} 0 {D}) ({L} {H} {D}) (0 {H} {D}) );
blocks ( hex (0 1 2 3 4 5 6 7) ({nx} {ny} 1) simpleGrading (1 1 1) );
edges ();
boundary (
  inlet  {{ type patch; faces ( (0 4 7 3) ); }}
  outlet {{ type patch; faces ( (1 2 6 5) ); }}
  walls  {{ type wall;  faces ( (0 1 5 4) (3 7 6 2) ); }}
  frontAndBack {{ type empty; faces ( (0 3 2 1) (4 5 6 7) ); }}
);
"""
    (case / "system" / "blockMeshDict").write_text(block_mesh_dict, encoding="utf-8")

    u_field = f"""
FoamFile {{ version 2.0; format ascii; class volVectorField; object U; }}
dimensions [0 1 -1 0 0 0 0];
internalField uniform ({V} 0 0);
boundaryField {{
  inlet  {{ type fixedValue; value uniform ({V} 0 0); }}
  outlet {{ type zeroGradient; }}
  walls  {{ type noSlip; }}
  frontAndBack {{ type empty; }}
}}
"""
    (case / "0" / "U").write_text(u_field.lstrip("\n"), encoding="utf-8")

    p_field = """
FoamFile { version 2.0; format ascii; class volScalarField; object p; }
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0;
boundaryField {
  inlet  { type zeroGradient; }
  outlet { type fixedValue; value uniform 0; }
  walls  { type zeroGradient; }
  frontAndBack { type empty; }
}
"""
    (case / "0" / "p").write_text(p_field.lstrip("\n"), encoding="utf-8")

    transport = f"""
FoamFile {{ version 2.0; format ascii; class dictionary; object transportProperties; }}
nu [0 2 -1 0 0 0 0] {nu:.8g};
"""
    (case / "constant" / "transportProperties").write_text(transport.lstrip("\n"), encoding="utf-8")

    control = f"""
FoamFile {{ version 2.0; format ascii; class dictionary; object controlDict; }}
application icoFoam;
startFrom startTime; startTime 0;
stopAt endTime; endTime {t_end:.6g};
deltaT {dt:.6g};
writeControl runTime; writeInterval {t_end/2:.6g};
purgeWrite 0; writeFormat ascii; writePrecision 6; writeCompression off;
timeFormat general; timePrecision 6; runTimeModifiable false;
"""
    (case / "system" / "controlDict").write_text(control.lstrip("\n"), encoding="utf-8")

    fv_schemes = """
FoamFile { version 2.0; format ascii; class dictionary; object fvSchemes; }
ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,U) Gauss linear; }
laplacianSchemes { default Gauss linear orthogonal; }
interpolationSchemes { default linear; }
snGradSchemes { default orthogonal; }
"""
    (case / "system" / "fvSchemes").write_text(fv_schemes.lstrip("\n"), encoding="utf-8")

    fv_solution = """
FoamFile { version 2.0; format ascii; class dictionary; object fvSolution; }
solvers {
  p { solver PCG; preconditioner DIC; tolerance 1e-06; relTol 0.05; }
  pFinal { $p; relTol 0; }
  U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-05; relTol 0; }
}
PISO { nCorrectors 2; nNonOrthogonalCorrectors 0; }
"""
    (case / "system" / "fvSolution").write_text(fv_solution.lstrip("\n"), encoding="utf-8")


def _read_field(path: Path) -> tuple[str, list]:
    """Parse an ascii OF field file; returns ('uniform'|'nonuniform', values)."""
    txt = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"internalField\s+(uniform|nonuniform)", txt)
    if not m:
        return "uniform", []
    if m.group(1) == "uniform":
        um = re.search(r"internalField\s+uniform\s+\(?\s*([-\d.eE+>() ]+)", txt)
        return "uniform", [um.group(1).strip()]
    seg = txt[m.start():]
    start = seg.index("(")
    if "(" in seg[start:start + 3]:        # vector list: inner (x y z) triples
        triples = re.findall(r"\(\s*([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s*\)", seg)
        if triples:
            return "nonuniform", [(float(a), float(b), float(c)) for a, b, c in triples]
    close = seg.index(")", start)          # scalar list: count line then '( values )'
    return "nonuniform", [float(x) for x in seg[start + 1:close].split()]


def _final_step_and_residuals(case: Path) -> tuple[float, dict]:
    log = case / "log.icoFoam"
    times = sorted(float(m.group(1)) for m in re.finditer(r"^Time = ([\d.eE+]+)", log.read_text(errors="replace"), re.M)) if log.is_file() else []
    res: dict[str, float] = {}
    if log.is_file():
        txt = log.read_text(errors="replace")
        for var in ("p", "Ux"):
            ms = re.findall(rf"[Ss]olving for {var}.*?[Ff]inal residual = ([-+\d.eE]+)", txt)
            if ms:
                res[f"final_residual_{var}"] = float(ms[-1])
    return (times[-1] if times else 0.0), res


def run_channel_case(H: float, L: float, W: float, V: float, rho: float, mu: float,
                     case_dir: Path, timeout: int | None = None) -> dict:
    """Build, mesh and solve the 2D channel; verify FV output against theory."""
    env = of_environment()
    if env is None or not find_tool("blockMesh") or not find_tool("icoFoam"):
        raise RuntimeError("OpenFOAM environment unavailable")
    case_dir.mkdir(parents=True, exist_ok=True)
    D = H / 4.0  # token span for the empty front/back
    ny = 24
    nx = int(max(24, min(240, round(24 * (L / H)))))
    nu = mu / rho
    umax_expect = 1.5 * V
    dt = 0.45 * min(L / nx, H / ny) / max(umax_expect, 1e-9)   # Co ≲ 0.8
    # Development needs both convection (flow-throughs) and cross-duct viscous
    # diffusion (H²/ν); take the larger horizon so the outlet profile can
    # actually approach the parabola we verify against.
    t_end = min(max(4.0 * L / V, 1.0 * H * H / nu if nu > 0 else 0.1, 0.1), 90.0)
    nsteps = t_end / dt
    if nsteps > 20000:
        nsteps = 20000.0
        t_end = nsteps * dt
    _write_case(case_dir, H, L, D, V, nu, nx, ny, dt, t_end)

    tout = min(int(timeout or DEFAULT_TIMEOUT), 1200)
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

    # ---- verify against plane-Poiseuille theory
    t_final, residuals = _final_step_and_residuals(case_dir)
    time_dirs = sorted((d for d in case_dir.iterdir() if re.fullmatch(r"[\d.]+", d.name) and float(d.name) > 0),
                       key=lambda d: float(d.name))
    U = _read_field(time_dirs[-1] / "U") if time_dirs else ("uniform", [f"({V} 0 0)"])
    P = _read_field(time_dirs[-1] / "p") if time_dirs else ("uniform", ["0"])
    if U[0] == "nonuniform" and U[1]:
        ux = [t[0] for t in U[1]]
        vmax_of = max(ux)
    else:
        vmax_of = V
    # Δp: column means at the inlet/outlet-adjacent cells (blockMesh numbers x
    # fastest). max(p) alone would mix in entrance-corner spikes; entrance losses
    # keep the estimate slightly above pure friction theory — that is physical.
    dp_of = 0.0
    if P[0] == "nonuniform" and len(P[1]) >= nx * ny:
        vals = P[1]
        pin = sum(vals[j * nx] for j in range(ny)) / ny
        pout = sum(vals[(nx - 1) + j * nx] for j in range(ny)) / ny
        dp_of = (pin - pout) * rho          # OF p is kinematic (p/ρ)
    pmax_of = (max(P[1]) * rho) if P[0] == "nonuniform" and P[1] else 0.0
    vmax_th = 1.5 * V
    dp_th = 12 * mu * L * V / H**2
    vmax_err = abs(vmax_of - vmax_th) / vmax_th * 100
    dp_err = abs(dp_of - dp_th) / dp_th * 100 if dp_th > 0 else 0.0
    metrics = {
        "solver_detail": f"icoFoam, {nx}x{ny} cells, dt={dt:.4g}s, endTime={t_end:.4g}s",
        "final_time_s": t_final,
        "vmax_openfoam_m_s": round(vmax_of, 6),
        "pressure_drop_openfoam_Pa": round(dp_of, 1),
        "pressure_max_cell_Pa": round(pmax_of, 1),
        "vmax_err_pct": round(vmax_err, 2),
        "pressure_drop_err_pct": round(dp_err, 2),
        "pressure_note": "Δp по средним колонкам входа/выхода; включает входные потери (выше чистого трения — это физично)",
        "verification_passed": bool(vmax_err < 25 and dp_err < 25),
        **residuals,
    }
    (case_dir / "openfoam_summary.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return {"metrics": metrics}
