from __future__ import annotations
from pathlib import Path
from ai_gel.core.runtime import find_tool, run

class OpenScadAdapter:
    def __init__(self) -> None:
        self.binary = find_tool("openscad")
        if not self.binary: raise RuntimeError("OpenSCAD unavailable; set AI_GEL_OPENSCAD_BIN")
    def build(self, source: str, parameters: dict, job_dir: Path) -> tuple[Path, Path, str]:
        model = job_dir / "model.scad"; model.write_text(source, encoding="utf-8")
        definitions = [x for k,v in parameters.items() if (x := f"{k}={self._literal(v)}")]
        stl, png = job_dir / "model.stl", job_dir / "preview.png"
        # Debian/Ubuntu builds may need an X display even for command-line exports.
        # Use Xvfb whenever available for both mesh and PNG; this is also safe for snapshots.
        xvfb = find_tool("xvfb-run")
        def headless(command: list[str]) -> list[str]:
            return [xvfb, "-a", *command] if xvfb else command
        export_command = [self.binary, *sum((["-D", d] for d in definitions), []), "--export-format", "binstl", "-o", str(stl), str(model)]
        result = run(headless(export_command), job_dir)
        if result.returncode: raise RuntimeError(f"OpenSCAD STL export failed:\n{result.stderr[-4000:]}")
        png_command = [self.binary, *sum((["-D", d] for d in definitions), []), "--render", "--imgsize", "1400,1000", "--viewall", "--autocenter", "-o", str(png), str(model)]
        rendered = run(headless(png_command), job_dir)
        return stl, png, result.stderr + "\n" + rendered.stderr
    @staticmethod
    def _literal(v: object) -> str:
        if isinstance(v, bool): return "true" if v else "false"
        if isinstance(v, str): return '"' + v.replace('"', '\\"') + '"'
        return str(v)
