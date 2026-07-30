"""Safe subprocess execution and tool discovery."""
from __future__ import annotations
import os, shutil, subprocess
from pathlib import Path

ROOT = Path(os.getenv("AI_GEL_WORKSPACE", "data/jobs")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)

def find_tool(name: str) -> str | None:
    # Explicit paths make containers and CI deterministic.
    configured = os.getenv(f"AI_GEL_{name.upper()}_BIN")
    return configured if configured and Path(configured).exists() else shutil.which(name)

def run(command: list[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    """No shell: model/spec input never becomes an executable command string."""
    return subprocess.run(command, cwd=cwd, text=True, capture_output=True, timeout=timeout, check=False)
