"""Image → part reconstruction: VLM reverse-engineering + RAG precedents + CAD
build + visual validation against the source image.

This is the "take a photo, get a model" pipeline. It composes the skills that
already exist in the platform (VLM describe/audit, engineering memory, CAD
engine) into one honest, inspectable flow:

    reference image
        │  1. vlm.describe_part  → engineering spec + draft CAD source
        │  2. memory.retrieve    → precedents (RAG) grounded in the description
        │  3. engine.execute     → build STL/STEP/FCStd + renders (optional)
        │  4. vlm.compare_images → does the built model match the photo? (optional)
        ▼
    { spec, precedents, job, validation }

Every stage degrades gracefully: if the LLM is unavailable, ``spec.status`` is
``not_run`` and the rest still runs (or returns early with an honest reason).
Validation never claims dimensional correctness — it is a visual comparison.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from ai_gel.core.runtime import ROOT
from ai_gel.core.schemas import EngineeringJobRequest
from ai_gel.core.engine import EngineeringEngine
from ai_gel.vlm import describe_part, compare_images


def reconstruct(image_path: Path, notes: str = "", *, auto_build: bool = True,
                validate: bool = True, engine_override: str | None = None,
                provider_id: str | None = None, model: str | None = None,
                project_id: str | None = None) -> dict:
    image_path = Path(image_path)
    result: dict = {"reference_image": str(image_path), "notes": notes}

    # 1) VLM reverse-engineer the image into a structured spec.
    desc = describe_part(image_path, notes, provider_id, model)
    result["describe"] = desc
    spec = desc.get("spec") if desc.get("status") == "completed" else None
    if spec is None:
        # Without a spec there is nothing to build; still return the diagnostic.
        result["status"] = "describe_" + desc.get("status", "not_run")
        return result

    brief = spec.get("description") or spec.get("shape_summary") or spec.get("name") or "reconstructed part"
    result["spec"] = spec
    result["brief"] = brief

    # 2) RAG precedents grounded in the derived description.
    if os.getenv("AI_GEL_DATABASE_URL"):
        try:
            from ai_gel.memory.store import EngineeringMemory
            items = EngineeringMemory().retrieve(brief, limit=6, project_id=project_id)
            result["precedents"] = [{"name": p.get("name"), "node_type": p.get("node_type"),
                                     "similarity": round(float(p.get("similarity", 0)), 3)}
                                    for p in items]
        except Exception as e:
            result["precedents_error"] = str(e)[:300]

    engine_name = (engine_override or spec.get("engine") or "openscad").lower()
    if engine_name not in ("openscad", "freecad"):
        engine_name = "openscad"
    source = spec.get("cad_source")
    if not auto_build or not source:
        result["status"] = "described" + ("" if source else "_no_source")
        return result

    # 3) Build the CAD model from the LLM-proposed source.
    try:
        req = EngineeringJobRequest(
            name=str(spec.get("name") or "reconstructed_part")[:100],
            engine=engine_name,
            source=str(source),
            parameters={k: v for k, v in (spec.get("parameters") or {}).items()})
        job = EngineeringEngine().execute(req)
        result["job"] = job.model_dump()
    except Exception as e:
        result["status"] = "build_failed"
        result["build_error"] = str(e)[:500]
        return result

    if job.state.value != "succeeded":
        result["status"] = "build_failed"
        return result

    # 4) Visual validation: compare the built render against the reference photo.
    if validate:
        previews = [a for a in job.artifacts if a.kind in ("preview", "view")]
        if previews:
            built_img = ROOT / previews[0].path
            if built_img.is_file():
                result["validation"] = compare_images(built_img, image_path, brief, provider_id, model)
            else:
                result["validation"] = {"status": "not_run", "reason": "built preview render missing"}
        else:
            result["validation"] = {"status": "not_run", "reason": f"engine {engine_name} produced no render"}

    result["status"] = "reconstructed"
    return result
