"""Ontology part-node schema.

The ontology is a library of concise, machine-checked "nodes-parts": a strong
(curator) LLM — or a human — describes a parametric part once; afterwards any
weaker model (or a user) only names a node and overrides a few parameters.

Every node is strictly validated (pydantic + rule checks) and may additionally
be *build-validated*: default parameters are pushed through the real CAD engine
and the mesh must come back watertight. A node that failed validation keeps
status 'draft' with the error recorded — nothing is silently trusted.
"""
from __future__ import annotations

import re
from pydantic import BaseModel, Field, field_validator

_NAME_RE = r"^[A-Za-z0-9][A-Za-z0-9 _()-]*$"
_PARAM_RE = r"^[a-z][a-z0-9_]{0,30}$"


class ParamDef(BaseModel):
    """One tunable parameter of a part node. Units are information-only (mm by
    convention) — validation is what protects the build."""
    name: str = Field(pattern=_PARAM_RE)
    label: str = Field(min_length=1, max_length=100)
    unit: str = Field(default="mm", max_length=20)
    default: float | int | str | bool
    min: float | None = None
    max: float | None = None
    options: list[str] | None = Field(default=None, max_length=24)
    role: str = Field(default="dimension", pattern="^(dimension|count|option|feature)$")

    @field_validator("max")
    @classmethod
    def _range(cls, v, info):
        if v is not None and info.data.get("min") is not None and v < float(info.data["min"]):
            raise ValueError("max must be >= min")
        return v


class PartNode(BaseModel):
    """A concise ontology node: name + tight description + one CAD template."""
    name: str = Field(min_length=2, max_length=80, pattern=_NAME_RE)
    category: str = Field(default="mechanical", max_length=40,
                          pattern=r"^[a-z0-9][a-z0-9_-]*$")
    description: str = Field(min_length=10, max_length=400)
    engine: str = Field(default="openscad", pattern="^(openscad|freecad)$")
    source: str = Field(min_length=20, max_length=200_000)
    parameters: list[ParamDef] = Field(default_factory=list, max_length=24)
    tags: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v):
        out = []
        for t in v:
            t = re.sub(r"[^A-Za-zА-Яа-яЁё0-9 _-]", "", str(t)).strip().lower()[:40]
            if t:
                out.append(t)
        return out[:12]

    def rule_warnings(self) -> list[str]:
        """Non-fatal inconsistencies worth reporting to the curator."""
        warns = []
        for p in self.parameters:
            if not re.search(rf"\b{re.escape(p.name)}\b", self.source):
                warns.append(f"parameter '{p.name}' never used in source")
            if p.options is None and isinstance(p.default, (int, float)) and not isinstance(p.default, bool):
                if p.min is not None and float(p.default) < float(p.min):
                    warns.append(f"parameter '{p.name}' default below min")
                if p.max is not None and float(p.default) > float(p.max):
                    warns.append(f"parameter '{p.name}' default above max")
        if self.engine == "openscad" and re.search(r"^\s*(import|include|use)\s*[<(]", self.source, re.M):
            warns.append("external libs/includes are not allowed in self-contained templates")
        return warns


def resolve_parameters(node: PartNode, overrides: dict | None) -> dict:
    """Merge overrides onto defaults with strict type/range/enum checking.

    Unknown override names and violated ranges are hard errors — this is the
    contract the (weaker) downstream model can rely on.
    """
    overrides = overrides or {}
    known = {p.name: p for p in node.parameters}
    unknown = sorted(set(overrides) - set(known))
    if unknown:
        raise ValueError(f"unknown parameter(s): {', '.join(unknown)}; known: {', '.join(sorted(known))}")
    out: dict[str, float | int | str | bool] = {}
    for p in node.parameters:
        v = overrides.get(p.name, p.default)
        if p.options is not None:
            v = str(v)
            if v not in p.options:
                raise ValueError(f"parameter '{p.name}' must be one of {p.options}, got {v!r}")
        elif isinstance(p.default, bool):
            if isinstance(v, str):
                v = v.strip().lower() in ("1", "true", "yes", "on")
            v = bool(v)
        elif isinstance(p.default, (int, float)):
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"parameter '{p.name}' must be a number, got {v!r}")
            if p.min is not None and v < float(p.min):
                raise ValueError(f"parameter '{p.name}'={v} below min {p.min}")
            if p.max is not None and v > float(p.max):
                raise ValueError(f"parameter '{p.name}'={v} above max {p.max}")
        out[p.name] = v
    return out


def node_card(row: dict) -> dict:
    """Compact, prompt-friendly view of a stored node (used by advise/picking)."""
    payload = row.get("payload") or {}
    return {
        "id": str(row.get("id", "")),
        "name": row.get("name"),
        "category": row.get("category"),
        "description": row.get("description"),
        "engine": payload.get("engine", "openscad"),
        "parameters": [
            {k: p.get(k) for k in ("name", "label", "unit", "default", "min", "max", "options") if p.get(k) is not None}
            for p in payload.get("parameters", [])
        ],
        "tags": payload.get("tags", []),
        "status": row.get("status", "draft"),
        "validation": row.get("validation") or {},
        # community trust: version counter, vote score and measured build stats
        "version": int(row.get("version") or 1),
        "score": int(row.get("score") or 0),
        "uses": int(row.get("uses") or 0),
        "success_rate": (round(int(row.get("builds_ok") or 0) / int(row["uses"]), 3)
                         if int(row.get("uses") or 0) else None),
    }
