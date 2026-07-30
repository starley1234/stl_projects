from __future__ import annotations
from pathlib import Path
from ai_gel.core.runtime import ROOT

def artifact_path(job_id: str, filename: str) -> Path:
    # A URL cannot escape the isolated job workspace.
    p=(ROOT/job_id/filename).resolve()
    if ROOT not in p.parents or not p.is_file(): raise FileNotFoundError('Artifact not found')
    return p

def job_file(path: str) -> Path:
    # Relative paths are interpreted from the workspace root, not the process CWD.
    p=Path(path)
    if not p.is_absolute(): p=ROOT/p
    p=p.resolve()
    if p != ROOT and ROOT not in p.parents: raise PermissionError('Only files inside AI_GEL_WORKSPACE may be accessed')
    return p
