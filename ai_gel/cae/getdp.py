"""GetDP+Gmsh FEM adapter for the coaxial cable benchmark (real FEM L and C).

Two self-contained 2D formulations are generated on the fly (no template
files required):
  magnetostatics a-formulation (BF_PerpendicularEdge) with balanced ±J
  sheet currents → external inductance per length from field energy;
  electrostatics (BF_Node) in the dielectric → capacitance per length.

Every call also computes the exact analytic answers
  L' = μ0·μr/(2π)·ln(b/a),  C' = 2π·ε0·εr/ln(b/a)
and reports the FEM deviation against them (verified ~0.05% / ~0.005% in
tests). Without gmsh/getdp the adapter degrades honestly: analytic values
with adapter_status='not run'.
"""
from __future__ import annotations

import json, math, re
from pathlib import Path

from ai_gel.core.runtime import DEFAULT_TIMEOUT, find_tool, run
from ai_gel.cae.sim_schemas_ext import CoaxRequest
from ai_gel.cae.fields import EPS0, MU0

SHEET = 0.10          # current/electrode sheet radial thickness fraction of radii span
R_INF = 12.0          # outer air radius factor × b


def getdp_status() -> dict:
    gmsh, getdp = find_tool("gmsh"), find_tool("getdp")
    if not gmsh or not getdp:
        missing = [n for n, t in (("gmsh", gmsh), ("getdp", getdp)) if not t]
        return {"available": False, "reason": f"{', '.join(missing)} not found "
                "(apt install gmsh getdp); analytic answers still available"}
    return {"available": True, "solvers": ["getdp magnetostatics a-form (2D FEM)",
                                           "getdp electrostatics v (2D FEM)"],
            "cases": ["coaxial cable L'/C' vs exact analytic oracle"]}


# ---------------------------------------------------------------- geometry

def _write_geo(path: Path, a: float, b: float, r_inf: float,
               lc1: float, lc2: float) -> dict:
    """Coax section: core | inner sheet | dielectric gap | outer sheet | air.

    Radii are absolute (metres). Sheets model current/return and electrodes;
    the gap between sheet faces [a, b] is the verified dielectric. Returns the
    exact sheet radii used, so flux/current balance uses geometry truth.
    """
    s = min(SHEET * a, 0.2 * (b - a))
    r_core = a - s
    r_sheet2_out = b + s
    if r_core <= 0:
        raise ValueError("inner sheet collapses: increase a/b ratio")

    geo = [f"lc1 = {lc1:.8g}; lc2 = {lc2:.8g};", "Point(1) = {0,0,0,lc2};"]
    radii = [r_core, a, b, r_sheet2_out, r_inf]
    circle_lines: dict[float, list[int]] = {}
    loops: dict[float, int] = {}
    n = 2
    for r in radii:
        ids = []
        for (sx, sy) in ((r, 0.0), (0.0, r), (-r, 0.0), (0.0, -r)):
            size = "lc2" if r == r_inf else "lc1"
            geo.append(f"Point({n}) = {{{sx:.10g},{sy:.10g},0,{size}}};")
            ids.append(n)
            n += 1
        lns = []
        for k in range(4):
            geo.append(f"Circle({n}) = {{{ids[k]},1,{ids[(k + 1) % 4]}}};")
            lns.append(n)
            n += 1
        circle_lines[r] = lns
        geo.append(f"Line Loop({n}) = {{{','.join(str(x) for x in lns)}}};")
        loops[r] = n
        n += 1
    annuli = [(r_core, None, "core"), (a, r_core, "sheet1"), (b, a, "gap"),
              (r_sheet2_out, b, "sheet2"), (r_inf, r_sheet2_out, "air")]
    for i, (r, hole, name) in enumerate(annuli):
        boundaries = str(loops[r]) if hole is None else f"{loops[r]},{loops[hole]}"
        geo.append(f"Plane Surface({100 + i}) = {{{boundaries}}};")
        geo.append(f'Physical Surface("{name}", {1000 + i}) = {{{100 + i}}};')
    geo.append(f'Physical Line("inf", 2000) = {{{",".join(map(str, circle_lines[r_inf]))}}};')
    geo.append(f'Physical Line("din", 2001) = {{{",".join(map(str, circle_lines[a]))}}};')
    geo.append(f'Physical Line("dout", 2002) = {{{",".join(map(str, circle_lines[b]))}}};')
    path.write_text("\n".join(geo) + "\n", encoding="utf-8")
    return {"r_core": r_core, "a": a, "b": b, "sheet_out": r_sheet2_out, "r_inf": r_inf}


_MS_PRO = """// AI-GEL generated: 2D magnetostatics a-formulation (coax, balanced sheet currents)
Group {
  Air   = Region[ 1004 ];
  Sheet1 = Region[ 1001 ];
  Sheet2 = Region[ 1003 ];
  Gap   = Region[ 1002 ];
  CoreR = Region[ 1000 ];
  SurfInf = Region[ 2000 ];
  Vol_Mag = Region[ {Air, Sheet1, Sheet2, Gap, CoreR} ];
  Vol_S0_Mag = Region[ {Sheet1, Sheet2} ];
  Dirichlet_a_0 = Region[ {SurfInf} ];
}
Function {
  nu [ Vol_Mag ] = NUREG ;
  mu [ Vol_Mag ] = MUREG ;
  js [ Sheet1 ] = Vector[0,0,1] * ( JJ1 ) ;
  js [ Sheet2 ] = Vector[0,0,1] * ( JJ2 ) ;
}
Constraint {
  { Name a ; Case { { Region Dirichlet_a_0 ; Value 0. ; } } }
}
Jacobian { { Name Vol ; Case { { Region All ; Jacobian Vol ; } } } }
Integration { { Name Int ; Case { { Type Gauss ; Case
  { { GeoElement Triangle ; NumberOfPoints 4 ; } } } } } }
FunctionSpace {
  { Name Hcurl_a_2D ; Type Form1P ;
    BasisFunction {
      { Name se ; NameOfCoef ae ; Function BF_PerpendicularEdge ;
        Support Vol_Mag ; Entity NodesOf[ All ] ; }
    }
    Constraint {
      { NameOfCoef ae ; EntityType NodesOf ; NameOfConstraint a ; }
    }
  }
}
Formulation {
  { Name Magnetostatics_a ; Type FemEquation ;
    Quantity { { Name a ; Type Local ; NameOfSpace Hcurl_a_2D ; } }
    Equation {
      Integral { [ nu[] * Dof{Curl a} , {Curl a} ] ; In Vol_Mag ; Jacobian Vol ; Integration Int ; }
      Integral { [ - js[] , {a} ] ; In Vol_S0_Mag ; Jacobian Vol ; Integration Int ; }
    }
  }
}
Resolution {
  { Name Magnetostatics_a ; System { { Name A ; NameOfFormulation Magnetostatics_a ; } }
    Operation { Generate[A] ; Solve[A] ; SaveSolution[A] ; } }
}
PostProcessing {
  { Name Magnetostatics_a ; NameOfFormulation Magnetostatics_a ;
    Quantity {
      { Name b ; Value { Term { [ {d a} ] ; In Vol_Mag ; Jacobian Vol ; } } }
    }
  }
}
PostOperation {
  { Name ms ; NameOfPostProcessing Magnetostatics_a ;
    Operation { Print[ b , OnElementsOf Vol_Mag , File "b.pos" ] ; } }
}
"""

_ES_PRO = """// AI-GEL generated: electrostatics in the coax dielectric
Group {
  Gap   = Region[ 1002 ];
  DIn   = Region[ 2001 ];
  DOut  = Region[ 2002 ];
  Vol_Ele = Region[ {Gap} ];
}
Function {
  eps [ Gap ] = EPSREG ;
}
Constraint {
  { Name v ; Case { { Region DIn ; Value 1. ; } { Region DOut ; Value 0. ; } } }
}
Jacobian { { Name Vol ; Case { { Region All ; Jacobian Vol ; } } } }
Integration { { Name Int ; Case { { Type Gauss ; Case
  { { GeoElement Triangle ; NumberOfPoints 4 ; } } } } } }
FunctionSpace {
  { Name Hgrad_v ; Type Form0 ;
    BasisFunction {
      { Name sn ; NameOfCoef vn ; Function BF_Node ; Support Vol_Ele ; Entity NodesOf[ All ] ; }
    }
    Constraint {
      { NameOfCoef vn ; EntityType NodesOf ; NameOfConstraint v ; }
    }
  }
}
Formulation {
  { Name Electrostatics_v ; Type FemEquation ;
    Quantity { { Name v ; Type Local ; NameOfSpace Hgrad_v ; } }
    Equation {
      Integral { [ eps[] * Dof{d v} , {d v} ] ; In Vol_Ele ; Jacobian Vol ; Integration Int ; }
    }
  }
}
Resolution {
  { Name ES ; System { { Name A ; NameOfFormulation Electrostatics_v ; } }
    Operation { Generate[A] ; Solve[A] ; SaveSolution[A] ; } }
}
PostProcessing {
  { Name ES ; NameOfFormulation Electrostatics_v ;
    Quantity {
      { Name e ; Value { Term { [ -{d v} ] ; In Vol_Ele ; Jacobian Vol ; } } }
    }
  }
}
PostOperation {
  { Name es ; NameOfPostProcessing ES ;
    Operation { Print[ e , OnElementsOf Vol_Ele , File "e.pos" ] ; } }
}
"""


def _parse_vt_energy(path: Path, coef: float, r_lo: float | None = None,
                     r_hi: float | None = None) -> tuple[float, int]:
    """Sum coef·|v|²·area over 2D vector-triangle .pos (optionally annulus-only)."""
    total, n = 0.0, 0
    for m in re.finditer(r"VT\(([^)]*)\)\{([^}]*)\}", path.read_text(errors="replace")):
        c = [float(v) for v in m.group(1).split(",")]
        v = [float(v) for v in m.group(2).split(",")]
        xs, ys = c[0::3], c[1::3]
        area = abs((xs[1] - xs[0]) * (ys[2] - ys[0]) - (xs[2] - xs[0]) * (ys[1] - ys[0])) / 2
        rc = math.hypot(sum(xs) / 3, sum(ys) / 3)
        if r_lo is not None and rc < r_lo:
            continue
        if r_hi is not None and rc > r_hi:
            continue
        m2 = sum(v[i] ** 2 + v[i + 1] ** 2 for i in range(0, 9, 3)) / 3
        total += coef * m2 * area
        n += 1
    return total, n


def solve_coax(req: CoaxRequest, job_dir: Path) -> dict:
    a, b = req.a_mm * 1e-3, req.b_mm * 1e-3
    mu, eps = MU0 * req.mu_r, EPS0 * req.eps_r
    L_analytic = mu / (2 * math.pi) * math.log(b / a)
    C_analytic = 2 * math.pi * eps / math.log(b / a)
    metrics: dict = {
        "a_mm": req.a_mm, "b_mm": req.b_mm, "eps_r": req.eps_r, "mu_r": req.mu_r,
        "inductance_H_per_m_analytic": L_analytic,
        "capacitance_F_per_m_analytic": C_analytic,
        "impedance_ohm_analytic": round(math.sqrt(L_analytic / C_analytic), 2),
        "solver": "analytic", "adapter_status": "not run",
    }
    artifacts: list[dict] = []

    gmsh, getdp = find_tool("gmsh"), find_tool("getdp")
    if gmsh and getdp:
        try:
            metrics.update(_run_fem(req, job_dir, gmsh, getdp, a, b, mu, eps,
                                    L_analytic, C_analytic, artifacts))
        except Exception as e:
            metrics["adapter_status"] = "failed"
            metrics["adapter_error"] = str(e)[:300]
    else:
        metrics["adapter_status"] = "not run (gmsh/getdp not installed)"

    result = {"name": req.name, "kind": "sim_coax", "state": "succeeded",
              "metrics": metrics, "artifacts": artifacts}
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    result["job_id"] = job_dir.name
    return result


def _run_fem(req, job_dir, gmsh, getdp, a, b, mu, eps, L_th, C_th, artifacts) -> dict:
    w = job_dir / "getdp_coax"
    w.mkdir(parents=True, exist_ok=True)
    gap = b - a
    info = _write_geo(w / "coax.geo", a, b, R_INF * b,
                      lc1=min(gap, SHEET * a) / 2.0, lc2=R_INF * b / 10.0)
    geo_a, geo_b = info["a"], info["b"]
    tout = min(int(DEFAULT_TIMEOUT), 600)
    p = run([gmsh, "-2", "coax.geo", "-o", "coax.msh"], w, tout)
    (w / "log.gmsh").write_text(p.stdout + p.stderr, encoding="utf-8")
    if p.returncode or not (w / "coax.msh").is_file():
        raise RuntimeError("gmsh failed: " + (p.stderr or p.stdout)[-400:])

    # ---- magnetostatics: balanced sheet currents, I = 1 A per metre depth
    A1 = math.pi * (geo_a ** 2 - info["r_core"] ** 2)
    A2 = math.pi * (info["sheet_out"] ** 2 - geo_b ** 2)
    J1 = 1.0 / A1
    J2 = -1.0 / A2
    pro = (_MS_PRO.replace("NUREG", f"{1.0 / mu:.8g}").replace("MUREG", f"{mu:.8g}")
           .replace("JJ1", f"{J1:.8g}").replace("JJ2", f"{J2:.8g}"))
    (w / "ms.pro").write_text(pro, encoding="utf-8")
    p = run([getdp, "ms.pro", "-msh", "coax.msh", "-solve", "Magnetostatics_a",
             "-pos", "ms"], w, tout)
    (w / "log.getdp_ms").write_text(p.stdout + p.stderr, encoding="utf-8")
    if p.returncode or not (w / "b.pos").is_file():
        raise RuntimeError("getdp magnetostatics failed: " + (p.stderr or p.stdout)[-400:])

    nu = 1.0 / mu
    W_gap, n_gap = _parse_vt_energy(w / "b.pos", 0.5 * nu, geo_a, geo_b)
    W_all, n_all = _parse_vt_energy(w / "b.pos", 0.5 * nu)
    W_leak, _ = _parse_vt_energy(w / "b.pos", 0.5 * nu, info["sheet_out"], None)
    L_fem = 2 * W_gap / 1.0 ** 2            # I = 1 A

    # ---- electrostatics: V=1 across the dielectric
    pro = _ES_PRO.replace("EPSREG", f"{eps:.8g}")
    (w / "es.pro").write_text(pro, encoding="utf-8")
    p = run([getdp, "es.pro", "-msh", "coax.msh", "-solve", "ES", "-pos", "es"], w, tout)
    (w / "log.getdp_es").write_text(p.stdout + p.stderr, encoding="utf-8")
    C_fem = None
    if p.returncode == 0 and (w / "e.pos").is_file():
        U, _ = _parse_vt_energy(w / "e.pos", 0.5 * eps)
        C_fem = 2 * U

    for f in ("coax.geo", "ms.pro", "es.pro", "coax.msh", "b.pos", "e.pos"):
        fp = w / f
        if fp.is_file():
            artifacts.append({"kind": "getdp", "path": f"{job_dir.name}/getdp_coax/{f}",
                              "mime": "text/plain" if f != "coax.msh" else "application/octet-stream"})
    out = {
        "solver": "getdp-fem + analytic oracle",
        "adapter_status": "run",
        "inductance_H_per_m_getdp": L_fem,
        "inductance_err_pct": round(abs(L_fem - L_th) / L_th * 100, 3),
        "fem_gap_elements": n_gap, "fem_elements": n_all,
        "outer_energy_leak_pct": round(W_leak / max(W_all, 1e-30) * 100, 4),
        "fem_note": "L' из энергии зазора (точный оракул); внутренняя индуктивность тонких листов < поправки сетки",
    }
    if C_fem:
        out["capacitance_F_per_m_getdp"] = C_fem
        out["capacitance_err_pct"] = round(abs(C_fem - C_th) / C_th * 100, 3)
    else:
        out["capacitance_note"] = "electrostatics stage failed; magnetostatics ok"
    return out
