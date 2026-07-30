# Engineering CAD environment

- `tools/openscad`: OpenSCAD nightly **2026.05.31**, supplied by the OpenSCAD snapshot/AppImage mirror; runs headlessly in this workspace.
- `renders/`: rendered PNG visual inspections.
- `exports/`: generated meshes.
- `reports/`: geometry and engineering reports.
- `tools/analyze_mesh.py`: evaluates a mesh's topology, mm dimensions, area, volume and components using `trimesh`.

## Commands
```bash
# CGAL render as a visual check
./tools/openscad -o renders/model.png --imgsize=1600,1200 --viewall --autocenter --render input.scad
# Export a binary STL
./tools/openscad -o exports/model.stl --export-format binstl input.scad
# Measure and validate it
python3 tools/analyze_mesh.py exports/model.stl
```

All OpenSCAD dimensions are interpreted as millimetres unless the model specifies otherwise.
