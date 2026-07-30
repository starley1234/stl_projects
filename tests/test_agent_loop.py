"""Autonomous agent session tests."""
import os
import shutil

import pytest

from ai_gel.memory.embedding import fallback_embedding
from ai_gel.agent_loop import Session, EVENT_KINDS


def _cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def test_fallback_embedding_is_semanticish():
    related = _cos(fallback_embedding("ring gear planetary module"),
                   fallback_embedding("internal ring gear z=63 module 1.25"))
    unrelated = _cos(fallback_embedding("ring gear planetary module"),
                     fallback_embedding("stakan dlya karandashey na stole"))
    assert related > 0.1
    assert unrelated < 0.05
    assert related > unrelated


def test_session_lifecycle_files(tmp_path, monkeypatch):
    monkeypatch.setattr("ai_gel.agent_loop.SESSIONS", tmp_path / "s")
    s = Session.create("test brief for bracket", {"load_n": 60}, None, None, None, 3, 1.0)
    assert s.exists()
    s.emit("note", "hello", {"a": 1})
    s.emit("build", "world")
    evs = s.events_after(0)
    assert [e["n"] for e in evs] == [1, 2]
    assert s.events_after(1) == [evs[1]]
    s.write_control({"stop": True})
    assert s.read_control()["stop"] is True
    with pytest.raises(PermissionError):
        s.safe_file("../../escape.txt")


@pytest.mark.skipif(not shutil.which("openscad"), reason="OpenSCAD not installed")
def test_agent_session_builds_documents_and_artifacts(tmp_path, monkeypatch):
    monkeypatch.setattr("ai_gel.agent_loop.SESSIONS", tmp_path / "s")
    monkeypatch.setenv("AI_GEL_WORKSPACE", str(tmp_path / "jobs"))
    # Re-import runtime-dependent singletons against the scratch workspace.
    import importlib
    import ai_gel.core.runtime
    importlib.reload(ai_gel.core.runtime)
    import ai_gel.core.security, ai_gel.core.engine, ai_gel.agent_loop
    importlib.reload(ai_gel.core.security)
    importlib.reload(ai_gel.core.engine)
    importlib.reload(ai_gel.agent_loop)
    monkeypatch.delenv("AI_GEL_DATABASE_URL", raising=False)
    monkeypatch.setattr(ai_gel.agent_loop, "SESSIONS", tmp_path / "s")
    s = ai_gel.agent_loop.Session.create("Кронштейн 60 Н", {"load_n": 60, "manufacturing": "fdm"},
                                         None, None, None, 3, 0.2)
    r = ai_gel.agent_loop.run_agent_session(s.id)
    assert r["status"] == "done"
    st = s.load()
    assert st["metrics_history"], "agent must build at least one model"
    kinds = {e["kind"] for e in s.events_after(0)}
    assert {"intake", "design", "build", "evaluate", "done"} <= kinds
    assert all(k in EVENT_KINDS for k in kinds)
    assert (s.dir / "spec.docx").is_file()
    assert (s.dir / "summary.pdf").is_file()
    assert any(a["kind"] == "mesh" for a in st["artifacts"])
    importlib.reload(ai_gel.core.runtime)  # restore default workspace for other tests
    importlib.reload(ai_gel.core.security)
    importlib.reload(ai_gel.core.engine)
    importlib.reload(ai_gel.agent_loop)
