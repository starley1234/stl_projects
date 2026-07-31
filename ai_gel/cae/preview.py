"""Compact field previews for UI heatmaps (downsampled 2D grids in result.json)."""
from __future__ import annotations

import numpy as np


def field_preview(field2d: np.ndarray, label: str, unit: str,
                  dx_mm: float, dy_mm: float, max_n: int = 64) -> dict:
    """Downsample (ny,nx) → ≤max_n per side; JSON-friendly flat list."""
    ny, nx = field2d.shape
    sy = max(1, int(np.ceil(ny / max_n)))
    sx = max(1, int(np.ceil(nx / max_n)))
    small = field2d[::sy, ::sx]
    return {"label": label, "unit": unit,
            "nx": int(small.shape[1]), "ny": int(small.shape[0]),
            "dx_mm": float(dx_mm * sx), "dy_mm": float(dy_mm * sy),
            "min": float(np.min(small)), "max": float(np.max(small)),
            "values": [round(float(v), 6) for v in small.ravel()]}
