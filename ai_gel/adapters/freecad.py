"""FreeCAD headless adapter. The input is a reviewed Python build script."""
from __future__ import annotations
from pathlib import Path
from ai_gel.core.runtime import find_tool, run

class FreeCadAdapter:
    def __init__(self) -> None:
        self.binary = find_tool("FreeCADCmd") or find_tool("freecadcmd")
        if not self.binary: raise RuntimeError("FreeCADCmd unavailable; install FreeCAD or set AI_GEL_FREECAD_BIN")
    def build(self, source: str, parameters: dict, job_dir: Path) -> tuple[Path, Path, str]:
        # Contract: script defines `doc` or creates an active document. Exports preserve editable B-Rep.
        script = job_dir / "model.py"
        footer = '''\nimport FreeCAD\ndoc = globals().get("doc", FreeCAD.ActiveDocument)\nif doc is None: raise RuntimeError("Build script must create doc")\ndoc.recompute()\ndoc.saveAs("model.FCStd")\nimport Import\nImport.export(doc.Objects, "model.step")\nImport.export(doc.Objects, "model.stl")\n'''
        script.write_text(source + footer, encoding="utf-8")
        result = run([self.binary, str(script)], job_dir, timeout=600)
        if result.returncode: raise RuntimeError(f"FreeCAD build failed:\n{result.stderr[-4000:]}")
        return job_dir/"model.stl", job_dir/"preview.png", result.stderr
