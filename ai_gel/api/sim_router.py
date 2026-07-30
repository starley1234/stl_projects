"""Simulation REST surface: internal 2D field solvers (EM) and channel flow,
plus the OpenFOAM-backed channel case when the binaries are available.

The interface stays deliberately small: three self-describing endpoints the
LLM/user can discover via GET /v1/sim/cases. All physics is computed for real
— FDM (scipy) for EM, exact/correlation solutions for channel flow, OpenFOAM
FV for the full channel case.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ai_gel.core.runtime import ROOT
from ai_gel.cae.sim_schemas import EmRequest, FlowRequest

router = APIRouter(prefix="/v1/sim", tags=["simulation"])


def _job_dir() -> Path:
    d = ROOT / ("sim_" + uuid.uuid4().hex[:12])
    d.mkdir(parents=True)
    return d


@router.get("/cases")
def list_cases():
    from ai_gel.cae.fields import em_cases_description
    from ai_gel.cae.flow import flow_cases_description
    from ai_gel.cae.openfoam import openfoam_status
    return {"em": em_cases_description(), "flow": flow_cases_description(),
            "openfoam": openfoam_status()}


@router.post("/flow")
def run_flow(x: FlowRequest):
    from ai_gel.cae.flow import solve_flow
    d = _job_dir()
    try:
        return solve_flow(x, d)
    except RuntimeError as e:
        raise HTTPException(422, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/em")
def run_em(x: EmRequest):
    from ai_gel.cae.fields import solve_em
    d = _job_dir()
    try:
        return solve_em(x, d)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(422, str(e))
