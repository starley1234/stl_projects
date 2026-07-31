"""Coil inductance: filament model vs Wheeler + textbook anchors."""
import math

import pytest

from ai_gel.cae.sim_schemas_ext import CoilRequest
from ai_gel.cae.inductance import (solve_coil, inductance_filament, inductance_wheeler,
                                   b_center_filament, coil_cases_description)
from ai_gel.cae.fields import MU0


@pytest.fixture()
def jobdir(tmp_path):
    d = tmp_path / "sim_coil"
    d.mkdir()
    return d


def test_filament_vs_wheeler_typical(jobdir):
    # 60 turns, R=20mm, L=30mm, d=0.5mm — methods must agree within a few %
    r = solve_coil(CoilRequest(turns=60, radius_mm=20, length_mm=30,
                               wire_diameter_mm=0.5, current_a=1.0), jobdir)
    m = r["metrics"]
    assert 90 < m["inductance_uH_filament"] < 150
    assert m["methods_deviation_pct"] < 5.0
    assert m["verification_passed"] is True
    # B centre: filament sum vs finite-solenoid estimate coil ~ μ0 n I cosθ
    n_per_m = 60 / 0.03
    cos = 0.015 / math.hypot(0.02, 0.015)
    b_est = MU0 * n_per_m * 1.0 * cos
    assert abs(m["b_center_mT"] * 1e-3 - b_est) / b_est < 0.10


def test_long_solenoid_limit():
    # Long thin coil: filament lands between the Nagaoka-corrected classic and
    # the plain classic (end effect lowers L; for D/L=0.1 Nagaoka K ≈ 0.95-0.96)
    n, R, L, dw = 400, 0.010, 0.20, 0.0004
    L_fil = inductance_filament(n, R, L, dw)
    L_classic = MU0 * n**2 * math.pi * R**2 / L
    L_whl = inductance_wheeler(n, R, L)
    assert 0.92 < L_fil / L_classic < 0.99          # Nagaoka end correction band
    assert abs(L_fil - L_whl) / L_fil < 0.03        # two independent methods agree


def test_single_turn_self():
    # One loop R=10mm, wire 0.5mm: L = μ0 R (ln(8R/a) - 2)
    L_fil = inductance_filament(1, 0.010, 0.0005, 0.0005)
    L_ref = MU0 * 0.010 * (math.log(8 * 0.010 / 0.00025) - 2.0)
    assert abs(L_fil - L_ref) / L_ref < 1e-9


def test_b_center_formula():
    # single turn: B(0) = μ0 I / (2R) exactly
    b = b_center_filament(1, 0.02, 0.001, 2.0)
    assert abs(b - MU0 * 2.0 / (2 * 0.02)) / (MU0 * 2.0 / (2 * 0.02)) < 1e-6


def test_packing_validation():
    with pytest.raises(Exception):
        CoilRequest(turns=100, radius_mm=10, length_mm=5, wire_diameter_mm=0.5)
    assert "coil" in coil_cases_description()
