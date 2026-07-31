"""Thermal solver: exact 1D oracles + absolute energy balance."""
import pytest

from ai_gel.cae.sim_schemas_ext import ThermalRequest
from ai_gel.cae.thermal import solve_thermal, thermal_cases_description, MATERIALS
import pydantic


@pytest.fixture()
def jobdir(tmp_path):
    d = tmp_path / "sim_th"
    d.mkdir()
    return d


def test_heated_plate_exact(jobdir):
    # Wide plate (8:1), both faces isothermal 20°C, uniform q: at the mid-length
    # the profile is 1D: T_mid = T0 + q H²/(8k) exactly.
    H_mm, W_mm, k, T0 = 10.0, 80.0, 50.0, 20.0
    qpm = 0.5  # W per metre depth over the whole cross-section
    r = solve_thermal(ThermalRequest(
        domain_mm=[W_mm, H_mm], grid=[161, 41], material="steel_carbon",
        sources=[{"shape": "rect", "x0": 0, "y0": 0, "x1": W_mm, "y1": H_mm, "power_w": qpm}],
        boundary={"mode": "isothermal", "t_ambient_c": T0},
        probes=[{"x": W_mm / 2, "y": H_mm / 2}]), jobdir)
    m = r["metrics"]
    H = H_mm * 1e-3
    qv = qpm / (H * (W_mm * 1e-3))                    # W/m³
    T_exact = T0 + qv * H**2 / (8 * k)
    got = m["probes"][0]["T_C"]
    assert abs(got - T_exact) / T_exact < 0.03
    assert m["energy_balance_err_pct"] < 5.0
    assert (jobdir / "field.vtk").is_file()
    assert m["field_preview"]["label"] == "T"


def test_two_temperature_plate_linear_flux(jobdir):
    # Two isothermal strips inside an adiabatic domain → 1D conduction between them.
    W_mm, H_mm, k = 100.0, 20.0, 160.0
    Th, Tc = 120.0, 40.0
    gap = 70e-3
    r = solve_thermal(ThermalRequest(
        domain_mm=[W_mm, H_mm], grid=[161, 33], material="aluminum",
        fixed=[{"name": "hot", "shape": "rect", "x0": 5, "y0": 0, "x1": 10, "y1": H_mm, "t_c": Th},
               {"name": "cold", "shape": "rect", "x0": 85, "y0": 0, "x1": 90, "y1": H_mm, "t_c": Tc}],
        boundary={"mode": "adiabatic"},
        probes=[{"x": 30, "y": H_mm / 2}, {"x": 65, "y": H_mm / 2}]), jobdir)
    m = r["metrics"]
    p1, p2 = m["probes"]
    # linear profile between strip faces x=10mm and x=85mm
    slope = (Tc - Th) / 0.075
    assert abs(p1["T_C"] - (Th + slope * 0.02)) < 2.0
    assert abs(p2["T_C"] - (Th + slope * 0.055)) < 2.0
    # per-region fluxes: hot strip sources, cold strip sinks — equal magnitude
    q_expect = k * (Th - Tc) / 0.075 * (H_mm * 1e-3)     # W per metre depth
    fx = m["fixed_region_fluxes_W_per_m"]
    assert fx["hot"] == pytest.approx(q_expect, rel=0.10)
    assert fx["cold"] == pytest.approx(-q_expect, rel=0.10)


def test_convection_energy_balance(jobdir):
    r = solve_thermal(ThermalRequest(
        domain_mm=[40, 40], grid=[81, 81], material="aluminum",
        sources=[{"shape": "disk", "x0": 20, "y0": 20, "r": 6, "power_w": 2.0}],
        boundary={"mode": "convection", "h_w_m2k": 25.0, "t_ambient_c": 25.0},
        probes=[{"x": 20, "y": 20}]), jobdir)
    m = r["metrics"]
    assert m["energy_balance_err_pct"] < 5.0
    assert m["convective_out_W_per_m"] == pytest.approx(
        m["total_source_power_W_per_m"], rel=0.05)
    assert m["probes"][0]["T_C"] > 25.0


def test_validation_contracts():
    with pytest.raises(pydantic.ValidationError):
        ThermalRequest(domain_mm=[20, 20], material="abs",
                       sources=[{"shape": "rect", "x0": 2, "y0": 2, "x1": 6, "y1": 6, "power_w": 1.0}],
                       boundary={"mode": "adiabatic"})
    with pytest.raises(pydantic.ValidationError):
        ThermalRequest(domain_mm=[20, 20], material="custom",
                       sources=[{"shape": "rect", "x0": 2, "y0": 2, "x1": 6, "y1": 6, "power_w": 1.0}])
    assert "plate" in thermal_cases_description()
