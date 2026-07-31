"""Air-core single-layer solenoid inductance — two independent methods.

Grover filament model: N circular filaments spaced over the winding length;
self-inductance of each loop (thin-wire, μr=1 inside) plus all mutuals via
Maxwell's coaxial-circle formula with complete elliptic integrals.

Wheeler (1928) empirical single-layer formula — independent cross-check.

The two agree to ~1-2% for typical proportions (reported as a metric).
Field check: on-axis centre induction via exact circular-filament sum.
"""
from __future__ import annotations

import json, math
from pathlib import Path

import numpy as np
from scipy.special import ellipe, ellipk

from ai_gel.cae.sim_schemas_ext import CoilRequest
from ai_gel.cae.fields import MU0


def coil_cases_description() -> dict:
    return {
        "coil": {
            "description": "Индуктивность однослойной воздушной катушки: филаментная модель Гровера "
                           "(self+mutual через эллиптические интегралы) И эмпирика Уилера — обе всегда, "
                           "расхождение в метриках. Поле в центре — точная сумма круговых витков.",
            "required": {"turns": "N", "radius_mm": "средний радиус", "length_mm": "длина намотки",
                         "wire_diameter_mm": "диаметр провода"},
            "optional": {"current_a": 1.0},
        },
    }


def _turn_positions(n: int, length: float) -> np.ndarray:
    pitch = length / n
    return np.linspace(-length / 2 + pitch / 2, length / 2 - pitch / 2, n)


def inductance_filament(n: int, radius: float, length: float, wire_d: float) -> float:
    """Grover filament model, SI henries."""
    zs = _turn_positions(n, length)
    a = wire_d / 2
    self_l = MU0 * radius * (math.log(8 * radius / a) - 2.0)
    total = n * self_l
    for i in range(n):
        dz = np.abs(zs[i + 1:] - zs[i])
        if dz.size == 0:
            continue
        k = 2 * radius / np.sqrt((2 * radius) ** 2 + dz ** 2)
        m = (2 * MU0 * radius / k) * ((1 - k ** 2 / 2) * ellipk(k ** 2) - ellipe(k ** 2))
        total += 2 * float(np.sum(m))
    return total


def inductance_wheeler(n: int, radius: float, length: float) -> float:
    """Wheeler single-layer formula (inch-based classic), SI henries."""
    r_in, l_in = radius * 39.37007874, length * 39.37007874
    l_uh = (r_in ** 2 * n ** 2) / (9 * r_in + 10 * l_in)
    return l_uh * 1e-6


def b_center_filament(n: int, radius: float, length: float, current: float) -> float:
    """On-axis centre induction, exact sum of circular filaments."""
    zs = _turn_positions(n, length)
    u = radius ** 2 / (radius ** 2 + zs ** 2) ** 1.5
    return float(MU0 * current / 2 * np.sum(u))


def solve_coil(req: CoilRequest, job_dir: Path) -> dict:
    R, Ln = req.radius_mm * 1e-3, req.length_mm * 1e-3
    dw = req.wire_diameter_mm * 1e-3
    L_fil = inductance_filament(req.turns, R, Ln, dw)
    L_whl = inductance_wheeler(req.turns, R, Ln)
    dev = abs(L_fil - L_whl) / ((L_fil + L_whl) / 2) * 100
    B0 = b_center_filament(req.turns, R, Ln, req.current_a)
    pitch = Ln / req.turns
    W = 0.5 * L_fil * req.current_a ** 2
    metrics = {
        "solver": "grover-filament + wheeler (2 независимых метода)",
        "inductance_uH_filament": round(L_fil * 1e6, 3),
        "inductance_uH_wheeler": round(L_whl * 1e6, 3),
        "methods_deviation_pct": round(dev, 2),
        "verification_passed": bool(dev < 15),
        "b_center_mT": round(B0 * 1e3, 5),
        "stored_energy_J": round(W, 9),
        "winding_pitch_mm": round(pitch * 1e3, 4),
        "packing_fill": round(dw / pitch, 4),
        "notes": "однослойная воздушная катушка (mu_r=1); филамент — точная классика Гровера, "
                 "Уилер — эмпирика ±(1-3)%"
    }
    # couple of sanity warnings — honest limits of the model
    warns = []
    if dev > 5:
        warns.append("расхождение методов >5% — экзотические пропорции (проверьте Гровера справочно)")
    if dw / pitch < 0.9:
        warns.append("намотка не вплотную (fill<0.9): реальная L ниже расчётной")
    if Ln / R < 0.5:
        warns.append("короткая толстая катушка: краевые эффекты растут, точность модели ниже")
    metrics["warnings"] = warns
    result = {"name": req.name, "kind": "sim_coil", "state": "succeeded",
              "metrics": metrics, "artifacts": []}
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    result["job_id"] = job_dir.name
    return result
