"""Minimal legacy-ASCII VTK writer (structured points) shared by the simulators."""
from __future__ import annotations

from pathlib import Path


def write_structured_points_vtk(path: Path, dims: tuple[int, int, int],
                                spacing: tuple[float, float, float],
                                origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
                                scalars: dict[str, tuple] | None = None,
                                vectors: dict[str, "object"] | None = None) -> Path:
    """scalars: {name: flat iterable of n floats}; vectors: {name: array-like (n,3)}."""
    nx, ny, nz = dims
    n = nx * ny * nz
    lines = ["# vtk DataFile Version 3.0", "AI-GEL simulation", "ASCII",
             "DATASET STRUCTURED_POINTS",
             f"DIMENSIONS {nx} {ny} {nz}",
             f"ORIGIN {origin[0]} {origin[1]} {origin[2]}",
             f"SPACING {spacing[0]} {spacing[1]} {spacing[2]}",
             f"POINT_DATA {n}"]
    for name, values in (scalars or {}).items():
        if len(values) != n:
            raise ValueError(f"scalar '{name}' has {len(values)} values, expected {n}")
        lines.append(f"SCALARS {name} float 1")
        lines.append("LOOKUP_TABLE default")
        for i in range(0, n, 6):
            lines.append(" ".join(f"{float(v):.6g}" for v in values[i:i + 6]))
    for name, arr in (vectors or {}).items():
        lines.append(f"VECTORS {name} float")
        flat = arr.reshape(n, 3) if hasattr(arr, "reshape") else arr
        for i in range(0, n, 2):
            row = " ".join(" ".join(f"{float(float(c)):.6g}" for c in flat[j]) for j in range(i, min(i + 2, n)))
            lines.append(row)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
