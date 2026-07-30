#!/usr/bin/env python3
"""Report printable-mesh topology, dimensions, volume and surface area."""
import sys
from pathlib import Path
import trimesh

if len(sys.argv) != 2:
    raise SystemExit('Usage: analyze_mesh.py path/to/model.stl')
p = Path(sys.argv[1])
mesh = trimesh.load_mesh(p, force='mesh')
if isinstance(mesh, trimesh.Scene): mesh = mesh.dump(concatenate=True)
b = mesh.bounds
ext = b[1] - b[0]
print(f'File: {p}')
print(f'Vertices / faces: {len(mesh.vertices):,} / {len(mesh.faces):,}')
print(f'Bounds, mm: X {ext[0]:.3f}, Y {ext[1]:.3f}, Z {ext[2]:.3f}')
print(f'Bounding box: {float(ext.prod()):.3f} mm³')
print(f'Surface area: {mesh.area:.3f} mm²')
print(f'Volume: {abs(mesh.volume):.3f} mm³ ({abs(mesh.volume)/1000:.3f} cm³)')
print(f'Watertight: {mesh.is_watertight}; winding consistent: {mesh.is_winding_consistent}')
print(f'Connected components: {len(mesh.split(only_watertight=False))}')
