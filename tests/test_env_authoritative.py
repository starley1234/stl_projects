"""The .env file must be authoritative: it overrides stale inherited env vars.

Regression for 'the UI shows the .env.example URL although my .env has a
different LOCAL_LLM_URL' — previously load_dotenv(override=False) let a stale
shell/container env var win over the .env value.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest


def test_env_first_wins_on_duplicate_keys(monkeypatch, tmp_path):
    """Regression: user's real value appears FIRST, a stale example value appears
    later in the same .env. The FIRST definition must win (the user's real one)."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LOCAL_LLM_URL=https://my_lm_studio.ai/api/v1\n"
        "LOCAL_LLM_MODEL=unsloth/gemma-4-12b-it\n"
        "# leftover stale example block below\n"
        "LOCAL_LLM_URL=http://127.0.0.1:1234/v1\n"
        "LOCAL_LLM_MODEL=unsloth/gemma-3-12b-it\n")
    monkeypatch.chdir(tmp_path)
    import ai_gel._env as envmod
    envmod.DOTENV_INFO.update(found=False, path=None, raw={}, duplicates=[], duplicate_detail={})
    envmod.bootstrap()
    import ai_gel.config as cfg
    p = cfg.providers()[0]
    assert p["base_url"] == "https://my_lm_studio.ai/api/v1"
    assert p["default_model"] == "unsloth/gemma-4-12b-it"
    # The diagnostic must flag the duplicate and mark the first as used.
    assert "LOCAL_LLM_URL" in envmod.DOTENV_INFO["duplicates"]
    det = envmod.DOTENV_INFO["duplicate_detail"]["LOCAL_LLM_URL"]
    assert det[0]["used"] is True and det[0]["value"].endswith("my_lm_studio.ai/api/v1")
    assert det[1]["used"] is False and "127.0.0.1:1234" in det[1]["value"]


def test_env_overrides_stale_export(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LOCAL_LLM_URL=http://the-real-url:5678/v1\nLOCAL_LLM_MODEL=real-model\n")
    monkeypatch.chdir(tmp_path)
    # Stale shell export with the old/example value.
    monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("LOCAL_LLM_MODEL", "unsloth/gemma-3-12b-it")

    # Re-run the bootstrap so it re-discovers .env in the new CWD.
    import ai_gel._env as envmod
    envmod.DOTENV_INFO.update(found=False, path=None)
    envmod.bootstrap()

    import ai_gel.config as cfg
    p = cfg.providers()[0]
    assert p["base_url"] == "http://the-real-url:5678/v1"
    assert p["default_model"] == "real-model"
    assert envmod.DOTENV_INFO["found"] is True
    assert str(envmod.DOTENV_INFO["path"]) == str(env_file)
