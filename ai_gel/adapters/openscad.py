from __future__ import annotations
from pathlib import Path
import trimesh
from ai_gel.core.runtime import find_tool, run

class OpenScadAdapter:
    def __init__(self) -> None:
        self.binary = find_tool("openscad")
        if not self.binary: raise RuntimeError("OpenSCAD unavailable; set AI_GEL_OPENSCAD_BIN")
    def build(self, source: str, parameters: dict, job_dir: Path, render_views: bool = True) -> tuple[Path, Path, str, list[Path]]:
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
        views = self._render_views(headless, definitions, model, stl, job_dir) if render_views else []
        return stl, png, (result.stderr + "\n" + rendered.stderr), views
    # Orthographic engineering views complement the main isometric preview.
    VIEWS = {"front": "90,0,0", "top": "0,0,0", "right": "90,0,90"}
    def _render_views(self, headless, definitions, model, stl, job_dir) -> list[Path]:
        try:
            # Framing distance follows the real mesh size, so a 5 mm pinion and a
            # 200 mm gearbox both fill the frame.
            mesh = trimesh.load_mesh(stl, force="mesh")
            dist = max(30.0, 2.4 * float(mesh.extents.max() if len(mesh.extents) else 30.0))
        except Exception:
            dist = 300.0
        out = []
        for name, rot in self.VIEWS.items():
            p = job_dir / f"preview_{name}.png"
            r = run(headless([self.binary, *sum((["-D", d] for d in definitions), []), "--render", "--imgsize", "900,700",
                              "--viewall", "--autocenter", f"--camera=0,0,0,{rot},{dist:.1f}", "-o", str(p), str(model)]), job_dir)
            if not r.returncode and p.exists() and p.stat().st_size > 1024:
                out.append(p)
        return out
    @staticmethod
    def _literal(v: object) -> str:
        if isinstance(v, bool): return "true" if v else "false"
        if isinstance(v, str): return '"' + v.replace('"', '\\"') + '"'
        return str(v)
