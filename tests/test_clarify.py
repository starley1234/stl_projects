"""Agent clarification gate: questions, pause to awaiting_input, answers, resume."""
import json
import shutil

import pytest

import ai_gel.agent_loop as al


@pytest.fixture()
def sessions_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "SESSIONS", tmp_path / "sessions")
    monkeypatch.delenv("AI_GEL_DATABASE_URL", raising=False)
    return tmp_path


def _fake_llm_factory(questions):
    def fake(state, messages, temperature=0.2):
        prompt = messages[-1]["content"]
        if "RETURN_CLARIFY" in prompt:
            return {"text": json.dumps({"questions": questions}, ensure_ascii=False)}
        if "Fill missing engineering fields" in prompt:
            return {"text": "{}"}
        if "RETURN_JSON_DESIGN" in prompt:
            return None                       # force the deterministic heuristic design
        return {"text": "pong"}
    return fake


Q_LOAD = {"id": "load_n", "question": "Какая рабочая нагрузка (Н)?",
          "options": [{"id": "50", "label": "до 50 Н"}, {"id": "150", "label": "50–150 Н"}],
          "reason": "Нагрузка задаёт сечение"}
Q_MAT = {"id": "material", "question": "Материал детали?", "options": [], "reason": "DFM"}


def test_sanitize_questions():
    raw = [Q_LOAD, {"id": "load_n", "question": "dup"}, {"question": ""}, "garbage",
           {"id": "x", "question": "Ок?", "options": [{"label": "да"}, {"bad": 1}, "no"]}]
    out = al.sanitize_questions(raw, 3)
    assert [q["id"] for q in out] == ["load_n", "x"]
    assert out[1]["options"] == [{"id": "да", "label": "да"}]
    assert al.sanitize_questions("notalist", 2) == []


def test_apply_answers_merges_and_coerces(sessions_tmp):
    s = al.Session.create("brief about bracket", {}, None, None, None, 3, 1.0)
    st = s.load()
    applied = al.apply_answers(st, {"load_n": "150", "material": "petg"}, "хочу жёстче")
    assert st["fields"]["load_n"] == 150.0
    assert st["fields"]["material"] == "petg"
    assert "хочу жёстче" in st["brief"]
    assert st["clarified"] is True
    assert applied["free_text"] == "хочу жёстче"


def test_gate_modes(sessions_tmp, monkeypatch):
    from ai_gel.agent_interview import clarify as rule_clarify
    import ai_gel.config as cfgmod
    s = al.Session.create("кронштейн", {}, None, None, None, 3, 1.0)
    st = s.load()
    st["llm_mode"] = "llm"
    readiness = rule_clarify(st["brief"], st["fields"])
    monkeypatch.setattr(al, "_llm_chat", _fake_llm_factory([Q_LOAD]))
    monkeypatch.setattr(cfgmod, "agent", lambda: {"clarify": "off", "clarify_max_questions": 2})
    assert al.maybe_ask_questions(s, st, readiness) == []
    monkeypatch.setattr(cfgmod, "agent", lambda: {"clarify": "always", "clarify_max_questions": 2})
    assert al.maybe_ask_questions(s, st, readiness)[0]["id"] == "load_n"
    st["clarified"] = True
    assert al.maybe_ask_questions(s, st, readiness) == []          # ask only once
    st["clarified"] = False
    st["llm_mode"] = "heuristic"
    assert al.maybe_ask_questions(s, st, readiness) == []          # no LLM → no asking


def test_session_pauses_and_resumes_after_answers(sessions_tmp, monkeypatch):
    import ai_gel.config as cfgmod
    monkeypatch.setattr(al, "_llm_chat", _fake_llm_factory([Q_LOAD, Q_MAT]))
    monkeypatch.setattr(cfgmod, "agent", lambda: {"clarify": "always", "clarify_max_questions": 2})
    s = al.Session.create("сделай кронштейн", {}, None, None, None, 3, 0.2)
    r = al.run_agent_session(s.id)
    assert r["status"] == "awaiting_input"
    st = s.load()
    assert st["status"] == "awaiting_input"
    assert [q["id"] for q in st["clarifying"]["questions"]] == ["load_n", "material"]
    kinds = [e["kind"] for e in s.events_after(0)]
    assert "clarify" in kinds
    # answer → clear → rerun: intake passes this time (no openscad needed afterwards
    # for this assertion; the session proceeds to build only if it can).
    al.apply_answers(st, {"load_n": "120", "material": "petg"}, None)
    st["status"] = "queued"
    s.save(st)
    if shutil.which("openscad"):
        r2 = al.run_agent_session(s.id)
        assert r2["status"] == "done"
        st2 = s.load()
        assert st2["fields"]["load_n"] == 120.0
        assert st2["metrics_history"], "agent must have built a model after clarification"
    else:
        st2 = s.load()
        assert st2["clarified"] is True
