"""Static application configuration (providers, embedding, RAG).

Single source of truth for connection parameters. Read from a YAML or JSON
file (default: config/ai_gel.yaml, override with AI_GEL_CONFIG). Secrets stay
in environment variables referenced by *_env keys; plain `api_key` is accepted
for local development convenience.

Example config/ai_gel.yaml:

providers:
  - name: lmstudio
    kind: openai_compatible          # openai_compatible | openrouter
    base_url: http://127.0.0.1:1234/v1
    api_key_env: LMSTUDIO_API_KEY    # or api_key: "..."
    default_model: qwen2.5-coder
    is_default: true
embedding:                           # RAG embedding model connection
  base_url: http://127.0.0.1:1234/v1
  model: text-embedding-nomic-embed-text-v1.5
  api_key_env: LMSTUDIO_API_KEY
  dimensions: 768                    # must stay 768 until the vector column is migrated
rag: { top_k: 8, hop_depth: 2 }

At API startup `sync_providers()` upserts the provider list into PostgreSQL so
existing endpoints keep working; the embedding section is consumed directly
(memory/store.py), no extra database row required — fixing the common
"RAG not connected" misconfiguration.
"""
from __future__ import annotations

import json, os
from pathlib import Path
from typing import Any

import yaml

_PATH = Path(os.getenv("AI_GEL_CONFIG", str(Path(__file__).resolve().parent.parent / "config" / "ai_gel.yaml")))
_cache: dict[str, Any] | None = None

_ENV_EXPR = __import__("re").compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _interpolate(value: Any) -> Any:
    """`${VAR}` / `${VAR:-default}` expansion in string leaves (12-factor).
    A whole-string placeholder keeps the env value verbatim; embedded
    placeholders only affect the text around them."""
    if isinstance(value, str):
        def repl(m):
            env = os.getenv(m.group(1))
            if env is not None:
                return env
            if m.group(2) is not None:
                return m.group(2)
            return m.group(0)          # leave unknown placeholders visible for postmortem
        return _ENV_EXPR.sub(repl, value)
    if isinstance(value, list):
        return [_interpolate(v) for v in value]
    if isinstance(value, dict):
        return {k: _interpolate(v) for k, v in value.items()}
    return value


def load(force: bool = False) -> dict:
    global _cache
    if _cache is not None and not force:
        return _cache
    cfg: dict = {}
    if _PATH.is_file():
        try:
            if _PATH.suffix.lower() == ".json":
                cfg = json.loads(_PATH.read_text(encoding="utf-8"))
            else:
                cfg = yaml.safe_load(_PATH.read_text(encoding="utf-8")) or {}
        except Exception as e:
            raise RuntimeError(f"AI_GEL config {_PATH} is invalid: {e}") from e
        if not isinstance(cfg, dict):
            raise RuntimeError(f"AI_GEL config {_PATH} must be a mapping")
    _cache = _interpolate(cfg)
    return _cache


def providers() -> list[dict]:
    raw = load().get("providers") or []
    out = []
    for p in raw:
        if isinstance(p, dict) and p.get("name") and p.get("base_url"):
            out.append(p)
    return out


def embedding() -> dict:
    return dict(load().get("embedding") or {})


def rag() -> dict:
    r = dict(load().get("rag") or {})
    return {"top_k": int(r.get("top_k", 8)),
            "hop_depth": int(r.get("hop_depth", 2)),
            # Stage-2 deterministic reranker (memory/rerank.py): over-fetch
            # stage-1 candidates, re-score with inspectable features.
            "rerank": bool(r.get("rerank", True)),
            "candidate_multiplier": max(1, int(r.get("candidate_multiplier", 3))),
            "rerank_weights": dict(r.get("rerank_weights") or {}) or None}


def agent() -> dict:
    """Autonomous-session behaviour. clarify: auto|always|off — should the LLM
    ask the user up to `clarify_max_questions` short questions when the brief
    is ambiguous (session pauses with status awaiting_input)."""
    a = dict(load().get("agent") or {})
    mode = str(a.get("clarify", "auto")).lower()
    return {"clarify": mode if mode in ("auto", "always", "off") else "auto",
            "clarify_max_questions": max(1, min(int(a.get("clarify_max_questions", 2)), 4))}


def ontology() -> dict:
    o = dict(load().get("ontology") or {})
    return {"seed_on_boot": bool(o.get("seed_on_boot", False))}


def sim() -> dict:
    s = dict(load().get("sim") or {})
    return {"openfoam_enabled": bool(s.get("openfoam_enabled", True)),
            "max_grid": max(81, min(int(s.get("max_grid", 300)), 300))}


def security() -> dict:
    """HTTP shields. rate_limit_rpm=0 disables the in-memory token bucket
    (per-token, else per-IP; X-Forwarded-For honoured behind Caddy). Body size
    cap protects the API from oversized uploads regardless of auth."""
    s = dict(load().get("security") or {})
    return {"rate_limit_rpm": max(0, min(int(os.getenv("AI_GEL_RATE_LIMIT_RPM", s.get("rate_limit_rpm", 0) or 0)), 100000)),
            "max_body_mb": max(1, min(int(os.getenv("AI_GEL_MAX_BODY_MB", s.get("max_body_mb", 25) or 25)), 500)),
            "headers": bool(s.get("headers", True))}


def api_key_for(entry: dict) -> str | None:
    if entry.get("api_key"):
        return str(entry["api_key"])
    if entry.get("api_key_env"):
        return os.getenv(str(entry["api_key_env"]))
    return None


def sync_providers(service) -> list[dict]:
    """Upsert config providers into the DB registry; return synced names."""
    synced = []
    for p in providers():
        row = {
            "name": p["name"],
            "kind": p.get("kind", "openai_compatible"),
            "base_url": p["base_url"],
            "api_key_env": p.get("api_key_env"),
            "enabled": bool(p.get("enabled", True)),
            "is_default": bool(p.get("is_default", False)),
            "default_model": p.get("default_model"),
            "proxy_url": p.get("proxy_url"),
            "proxy_env": p.get("proxy_env"),
            "config": {k: v for k, v in p.items() if k not in
                       {"name", "kind", "base_url", "api_key_env", "enabled",
                        "is_default", "default_model", "proxy_url", "proxy_env"}},
        }
        # A plain api_key must never reach the DB: inject it into this process'
        # environment under a synthetic variable name and reference that instead.
        if p.get("api_key"):
            env_name = p.get("api_key_env") or f"AI_GEL_KEY_{p['name'].upper().replace('-', '_')}"
            if not os.getenv(env_name):
                os.environ[env_name] = str(p["api_key"])
            row["api_key_env"] = env_name
        service.upsert(row)
        synced.append(row["name"])
    return synced
