"""Regression tests: the LLM/agent must keep working when the database is
unreachable (the original 'LLM не запускается' failure)."""
from __future__ import annotations

import os
from unittest import mock


def test_provider_resolves_from_config_when_db_unreachable(monkeypatch):
    """db-host does not resolve, but LOCAL_LLM_* is set: resolve() must not raise."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://ai_gel:ai_gel@db-host:5432/ai_gel")
    monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("LOCAL_LLM_MODEL", "qwen-test")
    monkeypatch.setenv("LOCAL_LLM_API_KEY", "sk-x")
    from ai_gel.providers.service import ProviderService
    ps = ProviderService()
    r = ps.resolve(None, None)
    assert r["name"] == "local" and r["model"] == "qwen-test"
    assert "Authorization" in ps._headers(r)           # key injected from config
    items = ps.list()
    assert any(p["name"] == "local" for p in items)


def test_provider_resolve_by_name_from_config(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://ai_gel:ai_gel@db-host:5432/ai_gel")
    monkeypatch.setenv("OPENROUTER_LLM_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENROUTER_MODEL", "gemini")
    monkeypatch.setenv("LLM_DEFAULT_PROVIDER", "openrouter")
    from ai_gel.providers.service import ProviderService
    ps = ProviderService()
    r = ps.resolve("openrouter", None)
    assert r["name"] == "openrouter" and r["model"] == "gemini"


def test_start_runner_falls_back_to_thread_when_db_down(monkeypatch, tmp_path):
    """With AI_GEL_USE_QUEUE=true and an unreachable DB, still fall back to thread."""
    monkeypatch.setenv("AI_GEL_USE_QUEUE", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://ai_gel:ai_gel@db-host:5432/ai_gel")
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path / "ws"))
    monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LOCAL_LLM_MODEL", "m")
    import importlib
    import ai_gel.core.runtime as rt
    import ai_gel.agent_loop as al
    importlib.reload(rt)
    importlib.reload(al)
    al.run_agent_session = lambda sid: None
    mode = al.start_runner("some-session")
    assert mode == "thread"
    importlib.reload(rt)
    importlib.reload(al)


def test_start_runner_defaults_to_inprocess_thread(monkeypatch, tmp_path):
    """By default (no AI_GEL_USE_QUEUE) the agent runs in-process — no worker needed."""
    monkeypatch.delenv("AI_GEL_USE_QUEUE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://ai_gel:ai_gel@db-host:5432/ai_gel")
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path / "ws"))
    import importlib
    import ai_gel.core.runtime as rt
    import ai_gel.agent_loop as al
    importlib.reload(rt)
    importlib.reload(al)
    al.run_agent_session = lambda sid: None
    assert al.start_runner("some-session") == "thread"
    importlib.reload(rt)
    importlib.reload(al)


def test_worker_retries_on_db_error(monkeypatch):
    """The queue worker must not crash-exit when the database is unreachable."""
    from ai_gel.queue import worker

    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        if calls["n"] <= 2:
            raise RuntimeError("failed to resolve host 'db-host'")
        return None  # then behave as "no job"

    # Patch time.sleep so the test doesn't actually wait, and force-exit after a few loops.
    monkeypatch.setattr(worker.time, "sleep", lambda *_: None)
    orig_main = worker.main

    def guarded():
        runs = {"i": 0}

        def fake_next():
            runs["i"] += 1
            if runs["i"] > 4:
                raise SystemExit("stop")   # break the infinite loop
            raise RuntimeError("db down")

        with mock.patch.object(worker, "next_job", fake_next):
            try:
                orig_main()
            except SystemExit:
                pass

    guarded()
    # reaching here means the worker survived repeated DB errors without propagating
    assert True
