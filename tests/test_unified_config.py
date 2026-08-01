"""Tests for the unified .env configuration contract."""
from __future__ import annotations

import importlib
import os

import pytest


def _reload_config():
    from ai_gel import config
    importlib.reload(config)
    return config


@pytest.fixture
def clean_env(monkeypatch):
    # Wipe the unified vars so each test is deterministic.
    for k in ("LOCAL_LLM_URL", "LOCAL_LLM_MODEL", "LOCAL_LLM_API_KEY",
              "OPENROUTER_LLM_URL", "OPENROUTER_MODEL", "OPENROUTER_API_KEY",
              "EMBEDDING_URL", "EMBEDDING_MODEL", "EMBEDDING_DIMENSIONS", "EMBEDDING_KEY",
              "LLM_DEFAULT_PROVIDER", "DATABASE_URL", "WORKSPACE_PATH",
              "MCP_SEARCH_URL", "MAIL_SERVER", "TELEGRAM_BOT_TOKEN",
              "PROJECT_NAME", "ENVIRONMENT", "APP_HOST", "APP_PORT"):
        monkeypatch.delenv(k, raising=False)
    # No YAML override file → pure env path.
    monkeypatch.setenv("AI_GEL_CONFIG", "/nonexistent/ai_gel.yaml")
    yield monkeypatch
    monkeypatch.delenv("AI_GEL_CONFIG", raising=False)
    importlib.reload(importlib.import_module("ai_gel.config"))


def test_env_providers_local_and_openrouter(clean_env):
    clean_env.setenv("LOCAL_LLM_URL", "http://127.0.0.1:1234/v1")
    clean_env.setenv("LOCAL_LLM_MODEL", "qwen")
    clean_env.setenv("LOCAL_LLM_API_KEY", "k1")
    clean_env.setenv("OPENROUTER_LLM_URL", "https://openrouter.ai/api/v1")
    clean_env.setenv("OPENROUTER_MODEL", "gemini")
    clean_env.setenv("LLM_DEFAULT_PROVIDER", "openrouter")
    cfg = _reload_config()
    names = [(p["name"], p["is_default"]) for p in cfg.providers()]
    assert names == [("local", False), ("openrouter", True)]
    default = [p for p in cfg.providers() if p["is_default"]][0]
    assert default["default_model"] == "gemini"
    assert cfg.api_key_for(default) is None  # openrouter key not set


def test_env_default_provider_defaults_to_local(clean_env):
    clean_env.setenv("LOCAL_LLM_URL", "http://x/v1")
    clean_env.setenv("LOCAL_LLM_MODEL", "m")
    cfg = _reload_config()
    assert cfg.providers()[0]["name"] == "local"
    assert cfg.providers()[0]["is_default"] is True


def test_env_embedding_block(clean_env):
    clean_env.setenv("EMBEDDING_URL", "http://e/v1")
    clean_env.setenv("EMBEDDING_MODEL", "qwen3-emb")
    clean_env.setenv("EMBEDDING_DIMENSIONS", "1024")
    clean_env.setenv("EMBEDDING_KEY", "sek")
    cfg = _reload_config()
    emb = cfg.embedding()
    assert emb["model"] == "qwen3-emb" and emb["dimensions"] == 1024
    assert cfg.api_key_for(emb) == "sek"


def test_env_app_and_extras(clean_env):
    clean_env.setenv("APP_PORT", "8117")
    clean_env.setenv("APP_HOST", "127.0.0.1")
    clean_env.setenv("ENVIRONMENT", "production")
    clean_env.setenv("MCP_SEARCH_URL", "http://mcp:8001/sse")
    clean_env.setenv("MCP_IMAGE_GEN_URL", "http://mcp:8002/sse")
    clean_env.setenv("MAIL_SERVER", "smtp.x")
    clean_env.setenv("TELEGRAM_BOT_TOKEN", "tt")
    cfg = _reload_config()
    assert cfg.app()["port"] == 8117 and cfg.app()["host"] == "127.0.0.1"
    assert cfg.app()["environment"] == "production"
    assert set(cfg.mcp()["servers"]) == {"search", "image_gen"}
    assert cfg.mail()["enabled"] is True
    assert cfg.messengers()["telegram_enabled"] is True


def test_yaml_providers_override_env(clean_env, tmp_path):
    # When a YAML file declares providers, it wins over env.
    f = tmp_path / "c.yaml"
    f.write_text("providers:\n  - name: yamlprov\n    kind: openai_compatible\n    base_url: http://y/v1\n    is_default: true\n")
    clean_env.setenv("AI_GEL_CONFIG", str(f))
    clean_env.setenv("LOCAL_LLM_URL", "http://env/v1")
    cfg = _reload_config()
    assert [p["name"] for p in cfg.providers()] == ["yamlprov"]


def test_empty_config_has_no_providers(clean_env):
    cfg = _reload_config()
    assert cfg.providers() == []
    assert cfg.embedding() == {}


def test_db_url_asyncpg_normalization(monkeypatch):
    import ai_gel._env as envmod
    assert envmod._normalize_db("postgresql+asyncpg://u:p@h:5432/d") == "postgresql://u:p@h:5432/d"
    assert envmod._normalize_db("postgresql+psycopg2://u:p@h/d") == "postgresql://u:p@h/d"
    assert envmod._normalize_db("postgresql://u:p@h/d") == "postgresql://u:p@h/d"


def test_vector_dimension_reconcile_noop_without_db(clean_env, monkeypatch):
    monkeypatch.delenv("AI_GEL_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from ai_gel.memory.store import ensure_vector_dimensions
    r = ensure_vector_dimensions(1024)
    assert r["applied"] is False
