"""Physics correctness of the built-in simulators (checked against analytics)."""
import math
import shutil

import pytest

from ai_gel.cae.sim_schemas import EmRequest, FlowRequest
from ai_gel.cae.fields import solve_em, em_cases_description, MU0, EPS0
from ai_gel.cae.flow import solve_flow, flow_cases_description

MU = 1.002e-3
RHO = 998.0


@pytest.fixture()
def jobdir(tmp_path):
    d = tmp_path / "sim_job"
    d.mkdir()
    return d


# ------------------------------------------------------------------ flow

def test_channel_laminar_exact(jobdir):
    H, L, V = 0.010, 0.500, 0.020
    r = solve_flow(FlowRequest(height_mm=10, length_mm=500, mean_velocity_m_s=V,
                               fluid="water", solver="internal"), jobdir)
    m = r["metrics"]
    assert m["regime"] == "laminar"
    assert abs(m["vmax_m_s"] - 1.5 * V) < 1e-9
    dp_exact = 12 * MU * L * V / H**2
    assert abs(m["pressure_drop_Pa"] - dp_exact) / dp_exact < 1e-3
    re_expect = RHO * V * (2 * H * 0.05 / (H + 0.05)) / MU
    assert abs(m["Re_Dh"] - re_expect) / re_expect < 0.01
    assert abs(m["darcy_friction"] - 96 / re_expect) / (96 / re_expect) < 0.01
    assert (jobdir / "field.vtk").is_file() and (jobdir / "profile.svg").is_file()
    assert (jobdir / "result.json").is_file()


def test_channel_flow_rate_input_and_turbulent(jobdir):
    # 30 l/min through 10x50 mm → V = 1.0 m/s → Re ≈ 18000 → turbulent (Blasius)
    r = solve_flow(FlowRequest(height_mm=10, length_mm=1000, flow_rate_l_min=30,
                               fluid="water", solver="internal"), jobdir)
    m = r["metrics"]
    assert abs(m["mean_velocity_m_s"] - 1.0) < 1e-3
    assert m["regime"] == "turbulent"
    re_ = m["Re_Dh"]
    assert abs(m["darcy_friction"] - 0.3164 * re_ ** -0.25) < 1e-6
    # air sanity
    ra = solve_flow(FlowRequest(height_mm=5, length_mm=200, mean_velocity_m_s=2.0,
                                fluid="air", solver="internal"), jobdir)
    assert ra["metrics"]["regime"] == "laminar" or ra["metrics"]["regime"] == "transitional"


def test_flow_validation_errors():
    with pytest.raises(Exception):
        FlowRequest(height_mm=10, length_mm=100)          # no flow input
    with pytest.raises(Exception):
        FlowRequest(height_mm=10, length_mm=100, mean_velocity_m_s=1, fluid="custom")


def test_openfoam_explicit_failure_when_missing(jobdir):
    from ai_gel.cae.openfoam import openfoam_available
    if openfoam_available():
        pytest.skip("OpenFOAM present; failure path n/a")
    with pytest.raises(RuntimeError, match="OpenFOAM not available"):
        solve_flow(FlowRequest(height_mm=2, length_mm=30, mean_velocity_m_s=0.02,
                               fluid="water", solver="openfoam"), jobdir)


# ------------------------------------------------------------------ EM

def test_electrostatics_plate_capacitor(jobdir):
    # Plates span the full width; mid-gap field must equal V/gap (1D field).
    r = EmRequest(mode="electrostatics", domain_mm=[40, 40], grid=[101, 101],
                  conductors=[{"shape": "rect", "x0": 0, "y0": 16, "x1": 40, "y1": 18, "voltage": 10},
                              {"shape": "rect", "x0": 0, "y0": 22, "x1": 40, "y1": 24, "voltage": 0}],
                  probes=[{"x": 20, "y": 20}])
    out = solve_em(r, jobdir)
    m = out["metrics"]
    probe = m["probes"][0]
    e_theory = 10 / 0.004
    assert abs(probe["E_V_m"] - e_theory) / e_theory < 0.05
    assert abs(probe["V"] - 5.0) < 0.3
    assert m["capacitance_pF_per_m"] > EPS0 * 0.040 / 0.004 * 1e12  # fringing adds energy
    lines = (jobdir / "field.vtk").read_text().splitlines()
    assert lines[0].startswith("# vtk") and "VECTORS E float" in lines


def test_magnetostatics_wire_vs_biot_savart(jobdir):
    i = 10.0
    r = EmRequest(mode="magnetostatics", domain_mm=[100, 100], grid=[121, 121],
                  currents=[{"shape": "wire", "x": 50, "y": 50, "i_a": i}],
                  probes=[{"x": 60, "y": 50}, {"x": 65, "y": 35}])
    out = solve_em(r, jobdir)
    for p in out["metrics"]["probes"]:
        dist = math.hypot(p["x_mm"] - 50, p["y_mm"] - 50) / 1000
        b_th = MU0 * i / (2 * math.pi * dist) * 1e3
        assert abs(p["B_mT"] - b_th) / b_th < 0.10, f"r={dist*1000}mm"
    assert out["metrics"]["biot_savart_mean_err_pct"] < 12
    assert out["metrics"]["total_current_A"] == pytest.approx(i, rel=0.02)


def test_em_validation_errors():
    with pytest.raises(Exception):
        EmRequest(mode="electrostatics", domain_mm=[40, 40],
                  conductors=[{"shape": "rect", "x0": 0, "y0": 5, "x1": 10, "y1": 8, "voltage": 5}])
    with pytest.raises(Exception):
        EmRequest(mode="magnetostatics", domain_mm=[40, 40], currents=[])
    with pytest.raises(Exception):
        EmRequest(mode="magnetostatics", domain_mm=[40, 40], grid=[400, 400],
                  currents=[{"shape": "wire", "x": 5, "y": 5, "i_a": 1}])


def test_cases_catalog_is_self_describing():
    em = em_cases_description()
    fl = flow_cases_description()
    assert set(em) == {"electrostatics", "magnetostatics"}
    assert "channel" in fl and set(fl["channel"]["fluids"]) >= {"air", "water"}
    for v in em.values():
        assert v["required"] and v["description"]
