"""Safe subprocess execution and tool discovery."""
from __future__ import annotations
import os, shutil, subprocess
from pathlib import Path

ROOT = Path(os.getenv("AI_GEL_WORKSPACE") or os.getenv("WORKSPACE_PATH", "data/jobs")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)

# Full-assembly CGAL exports of dense parametric models (gears) legitimately
# take minutes. Keep the default generous and overridable per deployment.
DEFAULT_TIMEOUT = int(os.getenv("AI_GEL_SUBPROCESS_TIMEOUT", "900"))

def find_tool(name: str) -> str | None:
    # Explicit paths make containers and CI deterministic.
    configured = os.getenv(f"AI_GEL_{name.upper()}_BIN")
    return configured if configured and Path(configured).exists() else shutil.which(name)

def run(command: list[str], cwd: Path, timeout: int | None = None, env: dict | None = None) -> subprocess.CompletedProcess[str]:
    """No shell: model/spec input never becomes an executable command string."""
    return subprocess.run(command, cwd=cwd, text=True, capture_output=True, timeout=timeout or DEFAULT_TIMEOUT, check=False,
                          env=(env if env is not None else None))
