from __future__ import annotations
import json, uuid
from pathlib import Path
from ai_gel.core.schemas import *
from ai_gel.core.runtime import ROOT
from ai_gel.core.geometry import inspect_mesh
from ai_gel.core.report import make_pdf
from ai_gel.adapters.openscad import OpenScadAdapter
from ai_gel.adapters.freecad import FreeCadAdapter

class EngineeringEngine:
    def execute(self, req: EngineeringJobRequest) -> JobResponse:
        job_id = uuid.uuid4().hex[:12]; d = ROOT / job_id; d.mkdir(parents=True)
        try:
            adapter = OpenScadAdapter() if req.engine == CadEngine.openscad else FreeCadAdapter()
            stl, png, log, views = adapter.build(req.source, req.parameters, d, render_views=getattr(req, "render_views", True))
            metrics = inspect_mesh(stl)
            # Solver adapters are deliberately explicit: never label geometry-only output as FEA/CFD validation.
            unavailable = [a.value for a in req.analyses if a != AnalysisType.geometry]
            if unavailable: metrics["requested_solver_modules"] = ", ".join(unavailable); metrics["solver_status"] = "not run: solver adapter/configuration required"
            report = d / "report.pdf"; make_pdf(report, req.name, metrics, log, png)
            arts = [Artifact(kind="source",path=f"{job_id}/model.{ 'scad' if req.engine==CadEngine.openscad else 'py'}",mime="text/plain"),Artifact(kind="mesh",path=f"{job_id}/{stl.name}",mime="model/stl"),Artifact(kind="report",path=f"{job_id}/report.pdf",mime="application/pdf")]
            if png.exists(): arts.append(Artifact(kind="preview",path=f"{job_id}/preview.png",mime="image/png"))
            for v in views: arts.append(Artifact(kind="view",path=f"{job_id}/{v.name}",mime="image/png"))
            if (d/"model.FCStd").exists(): arts.append(Artifact(kind="freecad_project",path=f"{job_id}/model.FCStd",mime="application/octet-stream"))
            if (d/"model.step").exists(): arts.append(Artifact(kind="step",path=f"{job_id}/model.step",mime="model/step"))
            (d/"result.json").write_text(json.dumps({"name":req.name,"state":"succeeded","metrics":metrics,"log":log,"artifacts":[a.model_dump() for a in arts]}, ensure_ascii=False, indent=2), encoding="utf-8")
            return JobResponse(id=job_id,name=req.name,state=JobState.succeeded,iterations=1,metrics=metrics,artifacts=arts)
        except Exception as exc:
            return JobResponse(id=job_id,name=req.name,state=JobState.failed,message=str(exc))
