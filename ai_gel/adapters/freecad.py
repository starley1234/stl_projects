"""FreeCAD headless adapter. The input is a reviewed Python build script.

Two execution modes:
- 'python': host python3 with PYTHONPATH pointed at FreeCAD's library dir —
  the reliable path on Debian/Ubuntu where distro freecadcmd can ship with a
  broken embedded interpreter;
- 'cmd': a working freecadcmd/FreeCADCmd binary (e.g. the Docker image's PPA).
"""
from __future__ import annotations
import os, shutil, subprocess, sys
from pathlib import Path
from ai_gel.core.runtime import find_tool, run

_LIB_DIRS = ("/usr/lib/freecad-python3/lib", "/usr/lib/freecad/lib", "/usr/lib64/freecad/lib")
_probe: tuple | None = None


def _python_probe() -> tuple | None:
    lib = next((d for d in _LIB_DIRS if (Path(d) / "FreeCAD.so").is_file() or (Path(d) / "FreeCAD.pyd").is_file()), None)
    candidates = [os.getenv("AI_GEL_FREECAD_PYTHON"), "/usr/bin/python3", shutil.which("python3"), sys.executable]
    for py in dict.fromkeys(c for c in candidates if c):
        for libdir in ([lib] if lib else list(_LIB_DIRS)):
            env = dict(os.environ)
            env["PYTHONPATH"] = libdir + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            try:
                p = subprocess.run([py, "-c", "import FreeCAD"], capture_output=True, timeout=30, env=env)
                if p.returncode == 0:
                    return ("python", py, env)
            except Exception:
                continue
    return None


class FreeCadAdapter:
    def __init__(self) -> None:
        global _probe
        if _probe is None:
            configured = os.getenv("AI_GEL_FREECAD_BIN")
            if configured and Path(configured).exists():
                _probe = ("cmd", configured, None)
            else:
                _probe = _python_probe()
                if _probe is None:
                    binary = find_tool("FreeCADCmd") or find_tool("freecadcmd")
                    if binary:
                        _probe = ("cmd", binary, None)
        if _probe is None:
            raise RuntimeError("FreeCAD unavailable; install FreeCAD (python module or FreeCADCmd) or set AI_GEL_FREECAD_BIN / AI_GEL_FREECAD_PYTHON")
        self.mode, self.binary, self.env = _probe

    def build(self, source: str, parameters: dict, job_dir: Path, render_views: bool = False):
        # Contract: script defines `doc` or creates an active document. Exports preserve editable B-Rep.
        script = job_dir / "model.py"
        # STL normals/tek density matter for downstream FDM/FEA: mesh the B-Rep
        # with explicit deflection instead of relying on Import.export defaults.
        footer = '''\nimport FreeCAD\ndoc = globals().get("doc", FreeCAD.ActiveDocument)\nif doc is None: raise RuntimeError("Build script must create doc")\ndoc.recompute()\nshapes = [o for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]\nif not shapes: raise RuntimeError("Build script produced no shapes")\ndoc.saveAs("model.FCStd")\nimport Import\nImport.export(shapes, "model.step")\nimport Mesh, MeshPart\nmesh_obj = doc.addObject("Mesh::Feature", "MeshExport")\nsh = shapes[0].Shape if len(shapes) == 1 else Part.Compound(shapes)\nmesh_obj.Mesh = MeshPart.meshFromShape(Shape=sh, LinearDeflection=0.1, AngularDeflection=0.5, Relative=False)\nMesh.export([mesh_obj], "model.stl")\n'''
        script.write_text(source + footer, encoding="utf-8")
        result = run([self.binary, str(script)], job_dir, timeout=600, env=self.env)
        stl, fcstd, step = job_dir / "model.stl", job_dir / "model.FCStd", job_dir / "model.step"
        if result.returncode or not stl.is_file():
            raise RuntimeError(f"FreeCAD build failed:\n{result.stderr[-2500:]}\n{result.stdout[-1500:]}")
        log = result.stderr + "\n" + result.stdout
        if not fcstd.is_file() or not step.is_file():
            log += "\n[warn] FCStd/STEP export missing; check the build script's export contract"
        return stl, job_dir / "preview.png", log, []
