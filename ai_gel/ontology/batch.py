"""Batch STL export: a parameter TABLE → a series of real instantiations.

Each row is run through the same strict contract as single instantiate()
(strict parameter resolution → real CAD engine) — nothing is faked: failed
rows are recorded with their error, the run result reports succeeded/failed
counts honestly. Output is a directory `batch_<hex>/` with one STL per row
(named by a template), a manifest.json, and a zip for one-click download.
"""
from __future__ import annotations

import json, re, uuid, zipfile
from pathlib import Path

from ai_gel.core.runtime import ROOT
from ai_gel.ontology.instantiate import instantiate
from ai_gel.ontology.store import OntologyStore

MAX_ROWS = 200


def _slug(v) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(v))
    return s.strip("_")[:40] or "v"


def _row_name(template: str, i: int, node_name: str, params: dict) -> str:
    try:
        s = template.format(i=i, name=node_name, **{k: _slug(v) for k, v in params.items()})
    except (KeyError, IndexError, ValueError):
        s = f"{node_name}_{i}"
    return re.sub(r"[^A-Za-z0-9._()-]+", "_", s)[:100] or f"{node_name}_{i}"


def batch_instantiate(node_id: str, rows: list[dict], name_template: str = "{name}_{i}",
                      project_id: str | None = None, max_rows: int = MAX_ROWS) -> dict:
    st = OntologyStore()
    row0 = st.get(node_id)
    if not row0:
        raise LookupError(f"ontology node {node_id} not found")
    node_name = row0["name"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("rows must be a non-empty list of parameter dicts")
    if len(rows) > max_rows:
        raise ValueError(f"too many rows: {len(rows)} > {max_rows}")

    out_dir = ROOT / ("batch_" + uuid.uuid4().hex[:12])
    out_dir.mkdir(parents=True)
    manifest = []
    n_ok = 0
    for i, params in enumerate(rows):
        if not isinstance(params, dict):
            manifest.append({"index": i, "status": "failed", "error": "row is not a dict"})
            continue
        entry = {"index": i, "parameters": params,
                 "name": _row_name(name_template, i, node_name, params)}
        try:
            r = instantiate(node_id, params, project_id=project_id,
                            name=entry["name"][:100], render_views=False)
            job = r["job"]
            stls = [a for a in job.get("artifacts", [])
                    if str(a.get("path", "")).lower().endswith(".stl")]
            if job.get("state") == "succeeded" and stls:
                src = ROOT / stls[0]["path"]
                dst = out_dir / (entry["name"] + ".stl")
                dst.write_bytes(src.read_bytes())
                entry.update(status="succeeded", job_id=job.get("id"),
                             file=dst.name, bytes=dst.stat().st_size)
                n_ok += 1
            else:
                entry.update(status="failed", job_id=job.get("id"),
                             error=job.get("message") or "build failed or no STL artifact")
        except Exception as e:                       # strict validation errors land here
            entry.update(status="failed", error=str(e)[:300])
        manifest.append(entry)

    summary = {"node_id": node_id, "node": node_name, "rows": len(rows),
               "succeeded": n_ok, "failed": len(rows) - n_ok,
               "batch_dir": out_dir.name}
    (out_dir / "manifest.json").write_text(
        json.dumps({**summary, "items": manifest}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    zip_path = out_dir / (out_dir.name + ".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(out_dir / "manifest.json", "manifest.json")
        for e in manifest:
            if e.get("status") == "succeeded":
                z.write(out_dir / e["file"], e["file"])
    summary.update(zip=f"{out_dir.name}/{zip_path.name}",
                   manifest=f"{out_dir.name}/manifest.json",
                   items=manifest)
    return summary
