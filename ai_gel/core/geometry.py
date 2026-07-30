from __future__ import annotations
from pathlib import Path
import trimesh

def inspect_mesh(path: Path) -> dict[str, float | bool | str]:
    mesh = trimesh.load_mesh(path, force="mesh")
    if isinstance(mesh, trimesh.Scene): mesh = mesh.dump(concatenate=True)
    if mesh.is_empty: raise ValueError("Generated mesh is empty")
    ext = mesh.extents
    # `split()` needs networkx/scipy. A missing optional graph helper must not discard
    # an otherwise valid CAD artifact; record the limitation instead.
    try:
        components = len(mesh.split(only_watertight=False))
    except Exception as exc:
        components = "unavailable: " + type(exc).__name__
    return {"vertices": len(mesh.vertices), "faces": len(mesh.faces), "size_x_mm": round(float(ext[0]), 4), "size_y_mm": round(float(ext[1]), 4), "size_z_mm": round(float(ext[2]), 4), "volume_mm3": round(abs(float(mesh.volume)), 4), "surface_mm2": round(float(mesh.area), 4), "watertight": bool(mesh.is_watertight), "winding_consistent": bool(mesh.is_winding_consistent), "components": components}
