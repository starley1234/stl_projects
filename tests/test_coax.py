"""Coax benchmark: analytic answers always, GetDP FEM verified when installed."""
import math

import pytest

from ai_gel.cae.sim_schemas_ext import CoaxRequest
from ai_gel.cae.getdp import solve_coax, getdp_status
from ai_gel.cae.fields import EPS0, MU0


@pytest.fixture()
def jobdir(tmp_path):
    d = tmp_path / "sim_coax"
    d.mkdir()
    return d


def test_analytic_contract(jobdir):
    r = solve_coax(CoaxRequest(a_mm=1.1, b_mm=2.9, eps_r=2.3, mu_r=1.0), jobdir)
    m = r["metrics"]
    L_th = MU0 / (2 * math.pi) * math.log(2.9 / 1.1)
    C_th = 2 * math.pi * EPS0 * 2.3 / math.log(2.9 / 1.1)
    assert abs(m["inductance_H_per_m_analytic"] - L_th) / L_th < 1e-12
    assert abs(m["capacitance_F_per_m_analytic"] - C_th) / C_th < 1e-12
    assert 30 < m["impedance_ohm_analytic"] < 60      # ~48 Ω for 2.3 dielectric
    if getdp_status()["available"]:                   # sandbox/Docker: real FEM
        assert m["solver"].startswith("getdp-fem")
        assert m["inductance_err_pct"] < 2.0
        assert m["capacitance_err_pct"] < 2.0
        assert m["outer_energy_leak_pct"] < 1.0
    else:
        assert m["adapter_status"].startswith("not run")


def test_validation():
    with pytest.raises(Exception):
        CoaxRequest(a_mm=3.0, b_mm=2.0)
    with pytest.raises(Exception):
        CoaxRequest(a_mm=3.0, b_mm=3.05)
