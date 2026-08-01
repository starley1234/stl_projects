"""Environment bootstrap (runs once at package import).

Goals:
* load a ``.env`` file from the working directory so the unified env-var
  configuration works for plain ``python -m ai_gel.server`` (no compose);
* bridge the unified variable names (``DATABASE_URL``, ``WORKSPACE_PATH`` …)
  to the legacy ``AI_GEL_*`` names still read across the codebase.

The ``.env`` file is **authoritative**. We parse it ourselves (deterministic
**first-wins** for duplicate keys — an explicit setting is never overridden by a
leftover default further down; ``export`` prefix, ``#`` comments, surrounding
quotes, BOM) and apply it with override. This removes ambiguity about which
``LOCAL_LLM_URL`` value wins.

``DOTENV_INFO`` records whether a ``.env`` was found, where, and the **raw
non-secret values** read from it (so "why is the wrong URL configured?" is
answerable from the UI / startup log).
"""
from __future__ import annotations

import os
import re

# Non-secret keys whose raw .env value is exposed for diagnostics.
_DIAG_KEYS = ("LOCAL_LLM_URL", "LOCAL_LLM_MODEL", "OPENROUTER_LLM_URL",
              "OPENROUTER_MODEL", "EMBEDDING_URL", "EMBEDDING_MODEL",
              "EMBEDDING_DIMENSIONS", "APP_PORT", "LLM_DEFAULT_PROVIDER",
              "DATABASE_URL")

# Deployment-specific keys the container/compose must control (e.g. WORKSPACE_PATH
# points at the mounted /workspace/data in Docker, not the .env's ./workspace).
# Applied from .env ONLY when not already set in the environment.
_PROTECTED_KEYS = ("WORKSPACE_PATH", "AI_GEL_WORKSPACE")

# Populated by bootstrap(); no secrets are stored here.
DOTENV_INFO: dict = {"found": False, "path": None, "raw": {}, "duplicates": [], "duplicate_detail": {}}


def mask_url(url: str | None) -> str:
    """Redact the password in a DB/connection URL for safe display."""
    if not url:
        return ""
    return re.sub(r"(://[^:/@\s]+):[^@\s]*@", r"\1:***@", url)


def _strip_inline_comment(val: str) -> str:
    """Drop a ` # comment` (space before #) when the value is unquoted."""
    if val and val[0] in ("'", '"'):
        return val
    if " #" in val:
        val = val.split(" #", 1)[0].rstrip()
    return val


def parse_env_file(path: str | None) -> tuple[dict, dict, dict]:
    """Parse a .env file → (values, occurrences, counts).

    Deterministic **FIRST-wins**: the first definition of a key is used, so an
    explicit setting is never overridden by a leftover default further down the
    file. Handles ``export KEY=value``, ``# comment`` lines, ``value # comment``,
    surrounding single/double quotes, and a leading BOM (utf-8-sig).

    ``occurrences`` maps key → [(value, line_no), …] for diagnostics.
    """
    values: dict = {}
    occurrences: dict = {}
    counts: dict = {}
    if not path or not os.path.isfile(path):
        return values, occurrences, counts
    try:
        # utf-8-sig transparently strips a leading BOM (Windows editors sometimes add it).
        with open(path, encoding="utf-8-sig") as f:
            lines = f.readlines()
    except Exception:
        return values, occurrences, counts
    for lineno, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        line = re.sub(r"^export\s+", "", line)
        key, _, val = line.partition("=")
        key = key.strip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        val = _strip_inline_comment(val.strip())
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        occurrences.setdefault(key, []).append((val, lineno))
        counts[key] = counts.get(key, 0) + 1
        if key not in values:           # FIRST-wins
            values[key] = val
    return values, occurrences, counts


def _find_env(cwd: str) -> str | None:
    """Locate a .env from cwd walking up to the filesystem root."""
    d = cwd
    while True:
        cand = os.path.join(d, ".env")
        if os.path.isfile(cand):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _load_env() -> None:
    global DOTENV_INFO
    path = _find_env(os.getcwd())            # matches the compose mount at /app/.env
    DOTENV_INFO["path"] = path
    DOTENV_INFO["found"] = bool(path)
    if not path:
        return
    values, occurrences, counts = parse_env_file(path)
    # Apply the file authoritatively (FIRST-wins). Deployment-specific keys are
    # applied only when not already set, so compose's WORKSPACE_PATH (/workspace/data)
    # is not clobbered by the .env's ./workspace.
    for k, v in values.items():
        if k in _PROTECTED_KEYS:
            os.environ.setdefault(k, v)
        else:
            os.environ[k] = v
    # Record raw non-secret values (masked for DATABASE_URL) + duplicate detail.
    DOTENV_INFO["raw"] = {k: (mask_url(values[k]) if k == "DATABASE_URL" else values[k])
                          for k in _DIAG_KEYS if k in values}
    dup_detail = {}
    for k, seen in occurrences.items():
        if counts.get(k, 0) > 1 and k in _DIAG_KEYS:
            dup_detail[k] = [{"value": (mask_url(v) if k == "DATABASE_URL" else v), "line": n,
                              "used": (n == seen[0][1])} for v, n in seen]
    DOTENV_INFO["duplicates"] = sorted(dup_detail.keys())
    DOTENV_INFO["duplicate_detail"] = dup_detail
    # python-dotenv is intentionally NOT run: it uses last-wins, which would
    # override our deterministic first-wins result. Keep semantics predictable.



def _alias(target: str, *sources: str) -> None:
    """Set ``target`` from the first present ``source`` if ``target`` is unset."""
    if os.getenv(target):
        return
    for s in sources:
        v = os.getenv(s)
        if v:
            os.environ[target] = v
            return


def _normalize_db(url: str) -> str:
    """``postgresql+asyncpg://`` / ``postgresql+psycopg2://`` → ``postgresql://``."""
    return re.sub(r"^postgresql\+(?:asyncpg|psycopg2)://", "postgresql://", url)


def bootstrap() -> None:
    _load_env()
    db = os.getenv("DATABASE_URL")
    if db and not os.getenv("AI_GEL_DATABASE_URL"):
        os.environ["AI_GEL_DATABASE_URL"] = _normalize_db(db)
    _alias("AI_GEL_WORKSPACE", "WORKSPACE_PATH")
    _alias("AI_GEL_PORT", "APP_PORT")


bootstrap()
