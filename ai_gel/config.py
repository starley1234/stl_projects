"""Unified application configuration.

Single source of truth that reads the **unified env-var contract**:

    PROJECT_NAME / ENVIRONMENT / APP_HOST / APP_PORT / APP_SECRET_KEY
    LLM_DEFAULT_PROVIDER (local|openrouter)
    LOCAL_LLM_URL / LOCAL_LLM_MODEL / LOCAL_LLM_API_KEY
    OPENROUTER_LLM_URL / OPENROUTER_MODEL / OPENROUTER_API_KEY
    EMBEDDING_URL / EMBEDDING_MODEL / EMBEDDING_DIMENSIONS / EMBEDDING_KEY
    DATABASE_URL / WORKSPACE_PATH
    MAIL_* / TELEGRAM_BOT_TOKEN
    MCP_<NAME>_URL (Model Context Protocol servers)
    AI_GEL_SUBPROCESS_TIMEOUT, RAG/agent/sim/security overrides …

The same module still understands the optional YAML file at
``config/ai_gel.yaml`` (override via ``AI_GEL_CONFIG``). When a YAML section is
present it takes precedence over env defaults — useful for explicit per-host
overrides in production. Plain deployments only need ``.env``.

At API startup ``sync_providers()`` is a no-op: providers are read directly
from ``.env`` (no DB registry). It is kept for call-site compatibility.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

_PATH = Path(os.getenv("AI_GEL_CONFIG", str(Path(__file__).resolve().parent.parent / "config" / "ai_gel.yaml")))
_cache: dict[str, Any] | None = None

_ENV_EXPR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))\}")


# --------------------------------------------------------------------------- #
#  Optional YAML layer (explicit override)
# --------------------------------------------------------------------------- #
def _interpolate(value: Any) -> Any:
    """`${VAR}` / `${VAR:-default}` expansion in string leaves (12-factor)."""
    if isinstance(value, str):
        def repl(m):
            env = os.getenv(m.group(1))
            if env is not None:
                return env
            if m.group(2) is not None:
                return m.group(2)
            return m.group(0)
        return _ENV_EXPR.sub(repl, value)
    if isinstance(value, list):
        return [_interpolate(v) for v in value]
    if isinstance(value, dict):
        return {k: _interpolate(v) for k, v in value.items()}
    return value


def load(force: bool = False) -> dict:
    """Return the optional YAML override file (cached). Env layer is separate."""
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


# --------------------------------------------------------------------------- #
#  App / generic settings (env-first)
# --------------------------------------------------------------------------- #
def app() -> dict:
    return {
        "project_name": os.getenv("PROJECT_NAME", "AI-GEL"),
        "environment": (os.getenv("ENVIRONMENT", "development") or "development").lower(),
        "host": os.getenv("APP_HOST", "0.0.0.0"),
        "port": _int(os.getenv("APP_PORT"), 8000),
        "secret_key": os.getenv("APP_SECRET_KEY", "") or None,
    }


def database() -> dict:
    url = os.getenv("AI_GEL_DATABASE_URL") or os.getenv("DATABASE_URL")
    from ai_gel._env import mask_url
    return {"url": url, "enabled": bool(url), "url_masked": mask_url(url)}


def workspace() -> str:
    return os.getenv("AI_GEL_WORKSPACE") or os.getenv("WORKSPACE_PATH", "data/jobs")


def subprocess_timeout() -> int:
    return _int(os.getenv("AI_GEL_SUBPROCESS_TIMEOUT"), 900)


def mail() -> dict:
    return {
        "server": os.getenv("MAIL_SERVER"),
        "port": _int(os.getenv("MAIL_PORT"), 465),
        "username": os.getenv("MAIL_USERNAME"),
        "password": os.getenv("MAIL_PASSWORD"),
        "from_address": os.getenv("MAIL_FROM_ADDRESS"),
        "use_ssl": _bool(os.getenv("SMTP_USE_SSL"), True),
        "enabled": bool(os.getenv("MAIL_SERVER")),
    }


def messengers() -> dict:
    return {"telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN"),
            "telegram_enabled": bool(os.getenv("TELEGRAM_BOT_TOKEN"))}


def mcp() -> dict:
    """MCP servers discovered as MCP_<NAME>_URL env vars (SSE or stdio hosts)."""
    servers: dict[str, str] = {}
    for key, val in os.environ.items():
        if key.startswith("MCP_") and key.endswith("_URL") and val:
            servers[key[len("MCP_"):-len("_URL")].lower()] = val
    return {"servers": servers, "count": len(servers)}


# --------------------------------------------------------------------------- #
#  LLM providers — env-derived, with optional YAML override
# --------------------------------------------------------------------------- #
def _env_providers() -> list[dict]:
    out: list[dict] = []
    default = (os.getenv("LLM_DEFAULT_PROVIDER") or "local").lower()
    local_url = os.getenv("LOCAL_LLM_URL")
    if local_url:
        out.append({
            "name": "local", "kind": "openai_compatible", "base_url": local_url.rstrip("/"),
            "default_model": os.getenv("LOCAL_LLM_MODEL") or "local-model",
            "api_key": os.getenv("LOCAL_LLM_API_KEY"),
            "is_default": default == "local", "enabled": True,
        })
    or_url = os.getenv("OPENROUTER_LLM_URL")
    if or_url:
        out.append({
            "name": "openrouter", "kind": "openrouter", "base_url": or_url.rstrip("/"),
            "default_model": os.getenv("OPENROUTER_MODEL") or "google/gemini-2.0-flash-lite:preview",
            "api_key": os.getenv("OPENROUTER_API_KEY"),
            "is_default": default == "openrouter" or not out, "enabled": True,
        })
    if out and not any(p["is_default"] for p in out):
        out[0]["is_default"] = True
    return out


def providers() -> list[dict]:
    """YAML providers win when present; otherwise env-derived providers."""
    raw = load().get("providers") or []
    yaml_out = [p for p in raw if isinstance(p, dict) and p.get("name") and p.get("base_url")]
    if yaml_out:
        return yaml_out
    return _env_providers()


def embedding() -> dict:
    """YAML embedding wins when present; otherwise env EMBEDDING_* (or {})."""
    raw = dict(load().get("embedding") or {})
    if raw.get("base_url") and raw.get("model"):
        return raw
    if os.getenv("EMBEDDING_URL") and os.getenv("EMBEDDING_MODEL"):
        return {
            "base_url": os.getenv("EMBEDDING_URL").rstrip("/"),
            "model": os.getenv("EMBEDDING_MODEL"),
            "api_key": os.getenv("EMBEDDING_KEY"),
            "dimensions": _int(os.getenv("EMBEDDING_DIMENSIONS"), 1024),
        }
    return {}


def rag() -> dict:
    r = dict(load().get("rag") or {})
    return {"top_k": _int(os.getenv("RAG_TOP_K"), int(r.get("top_k", 8))),
            "hop_depth": _int(os.getenv("RAG_HOP_DEPTH"), int(r.get("hop_depth", 2))),
            "rerank": _bool(os.getenv("RAG_RERANK"), bool(r.get("rerank", True))),
            "candidate_multiplier": max(1, int(r.get("candidate_multiplier", 3))),
            "rerank_weights": dict(r.get("rerank_weights") or {}) or None}


def agent() -> dict:
    a = dict(load().get("agent") or {})
    mode = str(os.getenv("AGENT_CLARIFY", a.get("clarify", "auto"))).lower()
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
    s = dict(load().get("security") or {})
    return {"rate_limit_rpm": max(0, min(int(os.getenv("AI_GEL_RATE_LIMIT_RPM", s.get("rate_limit_rpm", 0) or 0)), 100000)),
            "max_body_mb": max(1, min(int(os.getenv("AI_GEL_MAX_BODY_MB", s.get("max_body_mb", 25) or 25)), 500)),
            "headers": bool(s.get("headers", True))}


# --------------------------------------------------------------------------- #
#  Helpers / DB sync
# --------------------------------------------------------------------------- #
def api_key_for(entry: dict) -> str | None:
    if entry.get("api_key"):
        return str(entry["api_key"])
    if entry.get("api_key_env"):
        return os.getenv(str(entry["api_key_env"]))
    return None


def sync_providers(service) -> list[dict]:
    """No-op (kept for call-site compatibility). Providers come from .env via
    ``providers()`` and are resolved directly by ProviderService — no DB registry."""
    return []


# --------------------------------------------------------------------------- #
#  Small parsers
# --------------------------------------------------------------------------- #
def _int(v: str | None, default: int) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def _bool(v: str | None, default: bool) -> bool:
    if v is None:
        return default
    return str(v).strip().lower() in {"1", "true", "yes", "on"}
