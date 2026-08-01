"""Long-running autonomous engineering sessions.

One session = one brief. The agent iterates: understand → retrieve precedents
(RAG) → design (LLM or deterministic fallback) → build CAD → inspect geometry →
evaluate constraints → optimise parameters → DFM/cost → VLM visual audit →
write documentation → persist decisions to engineering memory → next revision.

Sessions persist under ROOT/agent_sessions/{id}:
  session.json  — full state, resumable after restarts
  events.jsonl  — append-only intermediate results (polled by the UI)
  control.json  — {"stop": bool} user control

The runner is profile-independent: the compose `worker` service executes kind
'agent' queue jobs, or the API starts a daemon thread when no DB is configured.
Budgets (max_hours/max_iterations) keep sessions finite but hours-long.
"""
from __future__ import annotations

import json, os, re, threading, time, uuid
from pathlib import Path

from ai_gel.core.runtime import ROOT
from ai_gel.agent_templates import (WALL_BRACKET_SCAD, bracket_parameters, minimum_volume_mm3,
                                    freecad_bracket_script)

SESSIONS = ROOT / "agent_sessions"
EVENT_KINDS = ("status", "intake", "clarify", "rag", "design", "build", "evaluate", "optimize",
               "dfm", "cost", "vlm", "docs", "memory", "decision", "note", "error", "done")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _masked_db() -> str:
    """Masked DATABASE_URL for diagnostics (so RAG failures name the target)."""
    try:
        from ai_gel._env import mask_url
        return mask_url(os.getenv("AI_GEL_DATABASE_URL") or os.getenv("DATABASE_URL")) or ""
    except Exception:
        return ""


class Session:
    def __init__(self, sid: str):
        self.id = sid
        self.dir = SESSIONS / sid
    @staticmethod
    def create(brief: str, fields: dict, provider_id: str | None, model: str | None,
               project_id: str | None, max_iterations: int, max_hours: float) -> "Session":
        sid = uuid.uuid4().hex[:12]
        SESSIONS.mkdir(parents=True, exist_ok=True)
        s = Session(sid)
        s.dir.mkdir(parents=True)
        s.save({
            "id": sid, "brief": brief, "fields": fields or {},
            "provider_id": provider_id, "model": model, "project_id": project_id,
            "auto_project": not project_id,
            "status": "queued", "error": "",
            "created_at": _now(), "updated_at": _now(),
            "cursor": 0, "iteration": 0,
            "max_iterations": max(1, min(int(max_iterations), 50)),
            "max_hours": max(0.05, min(float(max_hours), 48.0)),
            "llm_mode": "unknown", "spec": None, "accepted_job_id": None,
            "metrics_history": [], "artifacts": [], "summary": "", "plan_tail": [],
        })
        s.write_control({"stop": False})
        return s
    def exists(self) -> bool:
        return (self.dir / "session.json").is_file()
    def load(self) -> dict:
        return json.loads((self.dir / "session.json").read_text(encoding="utf-8"))
    def save(self, state: dict) -> None:
        state["updated_at"] = _now()
        tmp = self.dir / "session.json.tmp"
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.dir / "session.json")
    def read_control(self) -> dict:
        try:
            return json.loads((self.dir / "control.json").read_text(encoding="utf-8"))
        except Exception:
            return {"stop": False}
    def write_control(self, ctrl: dict) -> None:
        (self.dir / "control.json").write_text(json.dumps(ctrl), encoding="utf-8")
    def _event_seq(self) -> int:
        # Events are 1-based: consumers poll "strictly greater than the last seen
        # n" starting at 0, so the first event must have n>=1.
        n = 0
        p = self.dir / "events.jsonl"
        if p.exists():
            with p.open(encoding="utf-8") as f:
                for n, _ in enumerate(f, 1):
                    pass
        return n + 1
    def emit(self, kind: str, message: str, payload: dict | None = None, level: str = "info") -> dict:
        assert kind in EVENT_KINDS, kind
        seq = self._event_seq()
        ev = {"n": seq, "ts": _now(), "kind": kind, "level": level, "message": message,
              "payload": payload or {}}
        with (self.dir / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev
    def events_after(self, after: int, limit: int = 500) -> list[dict]:
        out = []
        p = self.dir / "events.jsonl"
        if p.exists():
            with p.open(encoding="utf-8") as f:
                for line in f:
                    ev = json.loads(line)
                    if ev["n"] > after:
                        out.append(ev)
                        if len(out) >= limit:
                            break
        return out
    def safe_file(self, rel: str) -> Path:
        p = (self.dir / rel).resolve()
        if self.dir.resolve() not in p.parents and p != self.dir.resolve():
            raise PermissionError("path escapes session dir")
        return p


# ---------------------------------------------------------------------------

def _llm_chat(state: dict, messages: list[dict], temperature: float = 0.2) -> dict | None:
    """LLM call through the configured provider (.env); None when unavailable — the agent
    must keep working anyway (explicitly marked heuristic mode)."""
    try:
        from ai_gel.providers.service import ProviderService
        return ProviderService().chat(messages, state.get("provider_id"), state.get("model"),
                                      temperature=temperature)
    except Exception:
        return None


def _extract_json(text: str) -> dict | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except Exception:
        return None


def _jl(payload) -> str:
    return json.dumps(payload, ensure_ascii=False)


def sanitize_questions(raw, max_q: int) -> list[dict]:
    """LLM-proposed questions, kept to a safe, displayable contract."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    seen: set[str] = set()
    for q in raw:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or f"q{len(out) + 1}")[:40]
        text = str(q.get("question") or "").strip()
        if not text or qid in seen:
            continue
        opts = []
        for o in (q.get("options") or [])[:4]:
            if isinstance(o, dict) and o.get("label"):
                opts.append({"id": str(o.get("id", o["label"]))[:40], "label": str(o["label"])[:120]})
        out.append({"id": qid, "question": text[:400], "options": opts,
                    "reason": str(q.get("reason", ""))[:200]})
        seen.add(qid)
        if len(out) >= max_q:
            break
    return out


def apply_answers(state: dict, answers: dict | None, free_text: str | None) -> dict:
    """Merge user clarifications into the session fields/brief (idempotent)."""
    applied: dict = {}
    for k, v in (answers or {}).items():
        key = str(k)[:40]
        if isinstance(v, str):
            vv = v.strip()
            if re.fullmatch(r"-?\d+(\.\d+)?", vv):
                vv = float(vv)
            v = vv
        state["fields"][key] = v
        applied[key] = v
    if free_text and free_text.strip():
        note = free_text.strip()[:2000]
        state["brief"] = state["brief"] + "\nУточнения пользователя: " + note
        applied["free_text"] = note
    state["clarified"] = True
    return applied


def maybe_ask_questions(session: Session, state: dict, readiness) -> list[dict]:
    """Let the LLM ask up to N short questions when the brief is unclear.

    Deterministic gate (config.agent().clarify: auto|always|off) + LLM content.
    Returns the question list (empty → proceed).
    """
    from ai_gel import config
    cfg = config.agent()
    mode = cfg.get("clarify", "auto")
    if mode == "off" or state.get("clarified") or state.get("llm_mode") != "llm":
        return []
    wants = mode == "always" or (readiness.level != "green")
    if not wants:
        return []
    max_q = int(cfg.get("clarify_max_questions", 2))
    r = _llm_chat(state, [{"role": "user", "content": (
        "RETURN_CLARIFY. You are AI-GEL's intake engineer. Judge whether the brief is "
        "unambiguous enough to design a real part safely. If critical info is missing or "
        f"ambiguous, ask up to {max_q} SHORT questions; otherwise ask none. "
        "Reply with ONE JSON object only: {\"questions\":[{\"id\":str,\"question\":str,"
        "\"options\":[{\"id\":str,\"label\":str}],\"reason\":str}]}.\n"
        "Context: " + _jl({"brief": state["brief"], "fields": state["fields"],
                           "missing": readiness.missing,
                           "already_known_defaults": {"material": "petg", "mounting": "bolts"}}))}])
    data = _extract_json(r["text"]) if r else None
    return sanitize_questions((data or {}).get("questions"), max_q)


def choose_engine(brief: str, fields: dict) -> str:
    e = str(fields.get("engine") or "").lower()
    if e in ("openscad", "freecad"):
        return e
    return "freecad" if "freecad" in (brief or "").lower() else "openscad"


def heuristic_design(brief: str, fields: dict, feedback: dict | None) -> dict:
    load = float(fields.get("load_n") or 60)
    width = float(fields.get("width_mm") or 60)
    params = bracket_parameters(load, width)
    revision = 0
    if feedback and feedback.get("previous_params"):
        prev = feedback["previous_params"]
        params["t"] = round(float(prev.get("t", params["t"])) + 1.0, 1)
        revision = int(feedback.get("revision", 0)) + 1
    engine = choose_engine(brief, fields)
    min_vol = minimum_volume_mm3(load, width)
    if engine == "freecad":
        return {
            "name": fields.get("part_name") or "wall_bracket",
            "engine": "freecad",
            "openscad_source": freecad_bracket_script(params),   # build source for the 'freecad' adapter
            "parameters": {},                                    # values are baked into the script header
            "_param_values": params,                             # kept for documentation/revision math
            "assumptions": [
                "FreeCAD B-Rep фичи (Part.makeBox/makeCylinder) — редактируемый .FCStd + STEP",
                "Эвристическое сечение: t = load/25 мм (FDM-правило, не расчёт)",
                "Параметрическая оптимизация сейчас выполняется только в OpenSCAD-варианте",
            ],
            "optimize": None,
            "revision": revision,
            "origin": "heuristic",
        }
    return {
        "name": fields.get("part_name") or "wall_bracket",
        "engine": "openscad",
        "openscad_source": WALL_BRACKET_SCAD,
        "parameters": params,
        "assumptions": [
            "Эвристическое сечение: t = load/25 мм (FDM-правило, не расчёт)",
            f"Отверстия Ø{params['hole_d']} под крепёж по нагрузке {load} Н",
        ],
        "optimize": {"parameter": "t", "values": [3, 4, 5, 6, 7],
                     "metric": "volume_mm3", "operator": ">=", "target": min_vol},
        "revision": revision,
        "origin": "heuristic",
    }


def llm_design(state: dict, feedback: dict | None) -> dict | None:
    fields = state["fields"]
    ctx = {
        "brief": state["brief"], "fields": fields,
        "feedback": feedback,
        "available_parameters": ["w", "d", "h", "t", "hole_d", "rib", "sp"],
    }
    prompt = (
        "RETURN_JSON_DESIGN. You are AI-GEL's CAD engineer. Reply with ONE JSON object only:\n"
        "{\"name\": str, \"engine\": \"openscad\"|\"freecad\", \"openscad_source\": str, \"parameters\": {..}, \"assumptions\": [str], "
        "\"optimize\": {\"parameter\": str, \"values\": [numbers], \"metric\": str, \"operator\": \"<=|>=\", \"target\": number}}\n"
        "Rules: engine 'openscad' → self-contained OpenSCAD (no libs), units mm, watertight CSG, "
        "parameters via variables with defaults; engine 'freecad' → a headless Python build script "
        "creating `doc` with fused Part features (no GUI calls). "
        "If feedback is present, FIX the reported violation. Context:\n" + _jl(ctx))
    r = _llm_chat(state, [{"role": "user", "content": prompt}])
    if not r:
        return None
    spec = _extract_json(r["text"])
    if spec and (spec.get("openscad_source") or spec.get("source")):
        spec["origin"] = "llm"
        spec.setdefault("parameters", {})
        if spec.get("engine") not in ("openscad", "freecad"):
            spec["engine"] = "openscad"
        return spec
    return None


def _register_build(session: Session, state: dict, result, label: str) -> None:
    for art in result.artifacts:
        state["artifacts"].append({"label": label, "kind": art.kind,
                                   "path": art.path, "mime": art.mime,
                                   "job_id": result.id})


def run_agent_session(sid: str) -> dict:
    session = Session(sid)
    state = session.load()
    deadline = time.time() + state["max_hours"] * 3600
    engine = None
    state["status"] = "running"
    session.save(state)

    def stop_requested() -> bool:
        return bool(session.read_control().get("stop"))

    def save(event_level: str = "info"):
        session.save(state)

    def check_stop() -> bool:
        if stop_requested():
            state["status"] = "stopped"
            session.emit("status", "Сессия остановлена пользователем", {"iteration": state["iteration"]}, "warn")
            save()
            return True
        return False

    from ai_gel.core.schemas import EngineeringJobRequest
    from ai_gel.core.engine import EngineeringEngine
    from ai_gel.agent_interview import clarify
    engine = EngineeringEngine()

    steps: list[str] = ["intake", "rag", "design_build", "finalize"]
    spec: dict | None = state.get("spec")
    violations: dict | None = None
    designed_once = spec is not None

    session.emit("status", "Агент запущен", {"max_hours": state["max_hours"],
                                             "max_iterations": state["max_iterations"]})
    try:
        while state["cursor"] < len(steps):
            if check_stop():
                return _finish(session, state, "stopped")
            if time.time() > deadline:
                session.emit("status", "Исчерпан бюджет времени сессии — завершение с текущими результатами", level="warn")
                break
            step = steps[state["cursor"]]

            # ------------------------------------------------- intake
            if step == "intake":
                readiness = clarify(state["brief"], state["fields"])
                state["readiness"] = readiness.model_dump()
                session.emit("intake",
                             f"Готовность ТЗ: {readiness.score}% ({readiness.level}). "
                             f"Не хватает: {', '.join(readiness.missing) or 'ничего'}",
                             {"score": readiness.score, "missing": readiness.missing})
                state["llm_mode"] = "llm" if _llm_chat(state, [{"role": "user", "content": "ping"}]) else "heuristic"
                session.emit("intake", f"Режим агента: {'LLM + инструменты' if state['llm_mode'] == 'llm' else 'эвристика (LLM недоступен)'}",
                             {})
                # LLM may fill gaps from the brief; else conservative defaults.
                if readiness.missing:
                    r = _llm_chat(state, [{"role": "user", "content":
                        "Fill missing engineering fields from the brief. Reply JSON only with keys "
                        + _jl(readiness.missing) + ". Brief: " + state["brief"]}])
                    filled = _extract_json(r["text"]) if r else None
                    if filled:
                        for k in readiness.missing:
                            v = filled.get(k)
                            if isinstance(v, str) and v.replace(".", "", 1).isdigit():
                                v = float(v)
                            if v not in (None, ""):
                                state["fields"][k] = v
                        session.emit("intake", "LLM дополнил поля ТЗ: " + ", ".join(sorted(filled)), {"filled": filled})
                    defaults = {"material": "petg", "load_n": 60, "mounting": "bolts",
                                "environment": "indoor", "manufacturing": "fdm"}
                    for k, v in defaults.items():
                        state["fields"].setdefault(k, v)
                # Clarification gate: when the brief is still ambiguous the LLM asks
                # a couple of short questions and the session pauses for the user.
                questions = maybe_ask_questions(session, state, readiness)
                if questions:
                    state["clarifying"] = {"questions": questions, "asked_at": _now()}
                    state["status"] = "awaiting_input"
                    session.emit("clarify",
                                 f"Перед стартом нужно уточнение ({len(questions)} вопр.). "
                                 "Ответьте через POST /answers или в веб-интерфейсе.",
                                 {"questions": questions}, "warn")
                    session.save(state)
                    return {"status": "awaiting_input", "session": sid}
                state["clarified"] = True
                session.emit("intake", "ТЗ финализировано: " +
                             ", ".join(f"{k}={v}" for k, v in sorted(state["fields"].items())),
                             {"fields": state["fields"]})
                state["cursor"] += 1
                save()

            # ------------------------------------------------- RAG
            elif step == "rag":
                if os.getenv("AI_GEL_DATABASE_URL"):
                    try:
                        from ai_gel.memory.store import EngineeringMemory
                        mem = EngineeringMemory()
                        if state.get("project_id") is None and state.pop("auto_project", True):
                            state["project_id"] = mem.add_project((state["brief"] or "agent session")[:80],
                                                                  state["brief"], {"session_id": sid})
                            session.emit("note", "Создан проект в инженерной памяти", {"project_id": state["project_id"]})
                        items = mem.retrieve(state["brief"], limit=6)
                        state["precedents"] = [{"name": p["name"], "similarity": round(float(p["similarity"]), 3),
                                                "related": len(p["related"])} for p in items]
                        session.emit("rag", f"RAG: релевантных записей {len(items)}",
                                     {"items": state["precedents"]})
                    except Exception as e:
                        session.emit("rag", f"RAG недоступен: {e}", level="warn", payload={"db": _masked_db()})
                else:
                    session.emit("rag", "БД не настроена — прецедентный поиск пропущен", level="warn")
                state["cursor"] += 1
                save()

            # ------------------------------------------------- design+build loop
            elif step == "design_build":
                converged = False
                accepted = None
                while state["iteration"] < state["max_iterations"] and time.time() < deadline:
                    if check_stop():
                        return _finish(session, state, "stopped")
                    it = state["iteration"] + 1
                    # --- design (LLM with repair attempts, else heuristic)
                    if not designed_once or violations:
                        feedback = violations
                        spec = designed_once and llm_design(state, feedback) or None
                        if violations and spec is None:
                            spec = llm_design(state, feedback)
                        if spec is None:
                            if state["llm_mode"] == "llm" and not designed_once:
                                for _ in range(2):
                                    spec = llm_design(state, None)
                                    if spec:
                                        break
                            if spec is None:
                                prev = violations or {}
                                fb = {"previous_params": (state.get("spec") or {}).get("parameters"),
                                      "revision": state["iteration"]} if prev else None
                                spec = heuristic_design(state["brief"], state["fields"], fb)
                        session.emit("design",
                                     f"Итерация {it}: вариант «{spec.get('name', 'design')}» "
                                     f"({'LLM' if spec.get('origin') == 'llm' else 'эвристика'}, rev.{spec.get('revision', 0)})",
                                     {"parameters": spec.get("parameters"),
                                      "assumptions": spec.get("assumptions", [])[:5]})
                    designed_once = True
                    state["spec"] = spec
                    save()
                    # --- build
                    engine_name = spec.get("engine", "openscad")
                    req = EngineeringJobRequest(
                        name=f"{spec.get('name', 'agent design')} rev{spec.get('revision', 0)}",
                        engine=engine_name,
                        source=str(spec.get("openscad_source") or spec.get("source")),
                        parameters={k: v for k, v in (spec.get("parameters") or {}).items()},
                    )
                    result = engine.execute(req)
                    if result.state.value != "succeeded":
                        violations = {"build_error": result.message[:500],
                                      "previous_params": spec.get("parameters")}
                        session.emit("build", f"Сборка упала: {result.message[:300]}", level="error")
                        state["iteration"] += 1
                        save()
                        continue
                    _register_build(session, state, result, f"build rev{spec.get('revision', 0)}")
                    m = result.metrics
                    state["metrics_history"].append({"iteration": it, "job_id": result.id, **{
                        k: m.get(k) for k in ("volume_mm3", "watertight", "size_x_mm", "size_y_mm", "size_z_mm", "components")}})
                    session.emit("build", f"Итерация {it}: STL готов — {m.get('faces')} граней, "
                                          f"{m.get('volume_mm3')} мм³, watertight={m.get('watertight')}",
                                 {"job_id": result.id, "metrics": m, "preview": f"{result.id}/preview.png"})
                    save()
                    # --- evaluate constraints
                    if not m.get("watertight"):
                        violations = {"watertight": False, "previous_params": spec.get("parameters")}
                        session.emit("evaluate", "Сетка не замкнута — нужна правка исходника", level="warn")
                        state["iteration"] += 1
                        save()
                        continue
                    violations = None
                    accepted = result
                    # --- optimize (parameter sweep with its own events)
                    plan = spec.get("optimize")
                    if plan and plan.get("values") and engine_name != "openscad":
                        session.emit("optimize", "Перебор параметров доступен только для OpenSCAD-спецификаций — пропуск", level="warn")
                        plan = None
                    if plan and plan.get("values"):
                        opt = _run_optimization(engine, req, plan, session, state)
                        if opt and opt.get("best"):
                            accepted = opt["best"]
                            spec["parameters"][plan["parameter"]] = opt["best_value"]
                            state["metrics_history"].append(
                                {"iteration": state["iteration"] + 1, "job_id": accepted.id,
                                 **{k: accepted.metrics.get(k) for k in
                                    ("volume_mm3", "watertight", "size_x_mm", "size_y_mm", "size_z_mm", "components")}})
                            session.emit("evaluate",
                                         f"Оптимум: {plan['parameter']}={opt['best_value']} → "
                                         f"{plan['metric']}={opt['best_metric']} (цель {plan['operator']} {plan['target']})",
                                         {"trace": opt["trace"]})
                        else:
                            session.emit("evaluate", "Ни один кандидат не прошёл ограничение — оставляю базовый вариант",
                                         {"trace": opt["trace"] if opt else []}, "warn")
                    # --- DFM / cost
                    stl_rel = f"{accepted.id}/model.stl"
                    try:
                        from ai_gel.dfm.checker import check as dfm_check, estimate as cost_estimate
                        from ai_gel.core.security import job_file
                        proc = str(state["fields"].get("manufacturing", "fdm"))
                        if proc in ("fdm", "cnc", "molding"):
                            dfm = dfm_check(job_file(stl_rel), proc)
                            session.emit("dfm", f"DFM ({proc}): замечаний {len(dfm['issues'])}"
                                                + (f", нависаний {dfm.get('overhang_faces', 0)}" if proc == "fdm" else ""),
                                         {"result": dfm}, "warn" if dfm["issues"] else "info")
                        cost = cost_estimate(job_file(stl_rel))
                        state["cost"] = cost
                        session.emit("cost", f"Материал ~{cost['material_g']} г, ~{cost['material_cost']} у.е., печать ~{cost['rough_print_hours']} ч",
                                     {"result": cost})
                    except Exception as e:
                        session.emit("dfm", f"DFM/cost пропущены: {e}", level="warn")
                    # --- VLM visual audit (only when the engine produced one)
                    try:
                        from ai_gel.vlm import audit_render
                        from ai_gel.core.security import artifact_path
                        previews = [a for a in accepted.artifacts if a.kind in ("preview", "view")]
                        if not previews:
                            session.emit("vlm", f"Превью отсутствует (движок {engine_name}) — визуальный аудит пропущен", level="note")
                        else:
                            first = previews[0].path.split("/", 1)[-1]
                            audit = audit_render(artifact_path(accepted.id, first),
                                                 state["brief"][:1000], state.get("provider_id"), state.get("model"))
                            status = audit.get("status")
                            session.emit("vlm", f"VLM аудит: {status}"
                                                + (f", pass={audit.get('audit', {}).get('pass')}" if status == "completed" else f" ({audit.get('reason', '')})"),
                                         {"audit": audit}, "info" if status == "completed" else "warn")
                    except Exception as e:
                        session.emit("vlm", f"VLM аудит недоступен: {e}", level="warn")
                    state["accepted_job_id"] = accepted.id
                    state["iteration"] = it
                    converged = True
                    save()
                    break
                if not converged and accepted is None:
                    session.emit("evaluate", "Не удалось получить рабочий вариант в пределах итераций", level="error")
                state["cursor"] += 1
                save()

            # ------------------------------------------------- finalize
            elif step == "finalize":
                _finalize(session, state)
                state["cursor"] += 1
                save()

        return _finish(session, state, "done")
    except Exception as e:
        state["status"] = "failed"
        state["error"] = str(e)[:1000]
        session.emit("error", f"Сессия аварийно завершена: {e}", level="error")
        session.save(state)
        return {"status": "failed", "error": state["error"]}


def _run_optimization(engine, req, plan, session: Session, state: dict) -> dict | None:
    metric, op, target = plan["metric"], plan["operator"], float(plan["target"])
    ok = (lambda x: x <= target) if op == "<=" else (lambda x: x >= target)
    trace, best = [], None
    vals = [float(v) for v in plan["values"][:10]]
    for value in vals:
        if session.read_control().get("stop"):
            break
        cand = req.model_copy(deep=True)
        cand.parameters[plan["parameter"]] = value
        r = engine.execute(cand)
        m = r.metrics.get(metric) if r.state.value == "succeeded" else None
        passed = isinstance(m, (int, float)) and ok(m)
        trace.append({"value": value, "metric": m, "passed": passed, "job_id": r.id})
        track = "PASS" if passed else "…"
        session.emit("optimize", f"  {plan['parameter']}={value} → {metric}={m} [{track}]",
                     {"value": value, "metric": m, "passed": passed})
        if passed:
            _register_build(session, state, r, f"optimize {plan['parameter']}={value}")
            best, val = r, value
            break
        state["iteration"] += 0  # candidate builds share the outer budget via time
    return {"best": best, "best_value": (vals[0] if best is None else value) if best else None,
            "best_metric": best.metrics.get(metric) if best else None, "trace": trace} if best else None


def _finalize(session: Session, state: dict) -> None:
    brief, fields = state["brief"], state["fields"]
    spec = state.get("spec") or {}
    jid = state.get("accepted_job_id")
    hist = state["metrics_history"]
    session.emit("docs", "Формирую документацию…")
    sections = [
        {"heading": "Техническое задание", "text": f"{brief}\n\nЗаполненные поля: {json.dumps(fields, ensure_ascii=False)}"},
        {"heading": "Принятое решение", "text": f"Вариант: {spec.get('name', '—')} (rev.{spec.get('revision', 0)}, "
                                                f"{'LLM' if spec.get('origin') == 'llm' else 'эвристика'}).\n"
                                                f"Параметры: {json.dumps(spec.get('parameters', {}), ensure_ascii=False)}\n"
                                                + "\n".join("• " + a for a in spec.get("assumptions", []))},
        {"heading": "Метрики итераций", "text": "\n".join(f"it{h['iteration']}: volume={h.get('volume_mm3')} мм³, "
                                                          f"watertight={h.get('watertight')}, job {h['job_id']}" for h in hist) or "нет"},
        {"heading": "Риски и ограничения", "text": "Прочностная оценка эвристическая, не FEA. Перед производством — "
                                                   "расчёт CalculiX и проверка инженером. DFM-замечания см. в событиях сессии."},
    ]
    try:
        from ai_gel.tools.gost_docs import create_gost_docx, create_gost_pdf
        designation = f"AGEL-{session.id[:8].upper()}-ТЗ"
        gost_sections = [
            {"heading": "ВВЕДЕНИЕ", "structural": True,
             "text": f"Настоящее техническое задание разработано автономным инженерным агентом "
                     f"AI-GEL (сессия {session.id}). Основание: запрос пользователя.\n{brief}"},
            {"heading": "1 Назначение и область применения", "structural": False,
             "text": f"Изделие: {spec.get('name', '—')}.\nЗаполненные поля: {json.dumps(fields, ensure_ascii=False)}"},
            {"heading": "2 Технические требования", "structural": False,
             "text": f"Вариант: {spec.get('name', '—')} (rev.{spec.get('revision', 0)}, "
                     f"{'LLM' if spec.get('origin') == 'llm' else 'эвристика'}).\n"
                     f"Параметры: {json.dumps(spec.get('parameters', {}), ensure_ascii=False)}\n"
                     + "\n".join("• " + a for a in spec.get("assumptions", []))},
            {"heading": "3 Контроль и результаты итераций", "structural": False,
             "text": "\n".join(f"итерация {h['iteration']}: объём {h.get('volume_mm3')} мм³, "
                               f"герметичность {h.get('watertight')}, job {h['job_id']}" for h in hist) or "нет"},
            {"heading": "ЗАКЛЮЧЕНИЕ", "structural": True,
             "text": "Прочностная оценка эвристическая, не FEA. Перед производством — расчёт "
                     "CalculiX и проверка инженером. DFM-замечания см. в событиях сессии."},
        ]
        p = session.dir / "spec.docx"
        create_gost_docx(p, title="Техническое задание",
                         sections=gost_sections,
                         product_name=spec.get("name", "Изделие AI-GEL"),
                         designation=designation, doc_name="Техническое задание")
        state["artifacts"].append({"label": "ТЗ по ГОСТ 2.105 (docx)", "kind": "document",
                                   "path": "spec.docx", "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
        p2 = session.dir / "summary.pdf"
        create_gost_pdf(p2, title="Пояснительная записка — итоги сессии",
                        sections=[{"heading": s["heading"], "structural": s.get("structural", False),
                                   "text": s["text"][:600]} for s in gost_sections],
                        product_name=spec.get("name", "Изделие AI-GEL"),
                        designation=designation.replace("ТЗ", "ПЗ"),
                        doc_name="Пояснительная записка")
        state["artifacts"].append({"label": "ПЗ по ГОСТ (pdf)", "kind": "document", "path": "summary.pdf",
                                   "mime": "application/pdf"})
        state["_gost_sections"] = gost_sections
        session.emit("docs", "Документация ЕСКД готова: spec.docx (ГОСТ 2.104/2.105), summary.pdf",
                     {"files": ["spec.docx", "summary.pdf"], "designation": designation})
    except Exception as e:
        session.emit("docs", f"Документы не созданы: {e}", level="warn")
    # memory persistence
    if os.getenv("AI_GEL_DATABASE_URL") and state.get("project_id"):
        try:
            from ai_gel.memory.store import EngineeringMemory
            mem = EngineeringMemory()
            root = mem.add_node(state["project_id"], "cad_solution", spec.get("name", "agent design"),
                                f"Autonomous session {session.id}: {brief[:200]}",
                                {"session_id": session.id, "job_id": jid,
                                 "parameters": spec.get("parameters", {})})
            for art in state["artifacts"]:
                nid = mem.add_node(state["project_id"], "artifact", art["kind"] + " " + art["label"],
                                   json.dumps(art, ensure_ascii=False), {"mime": art["mime"]})
                mem.link(root, nid, "produces")
            for h in hist:
                mem.log_decision(state["project_id"], problem=brief[:200],
                                 decision=f"iteration {h['iteration']} accepted: job {h['job_id']}",
                                 evidence=h, outcome="built", job_id=h["job_id"])
            # auto-ingest the session spec for future semantic search: versions
            # (spec_rev) make successive revisions distinguishable in retrieval
            try:
                from ai_gel.memory.ingest import ingest_document
                # ГОСТ-структура спецификации информативнее для семантического поиска
                spec_src = state.get("_gost_sections") or sections
                spec_text = "\n\n".join(f"{s['heading']}\n{s['text']}" for s in spec_src)
                ing = ingest_document(
                    mem, state["project_id"],
                    f"Спецификация сессии {session.id} rev{spec.get('revision', 0)}",
                    spec_text, doc_type="session_spec",
                    extra_props={"spec_rev": int(spec.get("revision", 0)),
                                 "session_id": session.id, "job_id": jid,
                                 "agent_ingest": True})
                mem.link(root, ing["document_node"], "documents")
            except Exception as e:
                session.emit("memory", f"Авто-ингест спецификации пропущен: {e}", level="warn")
            session.emit("memory", f"Память обновлена: {len(state['artifacts']) + 1} узлов, {len(hist)} решений",
                         {"project_id": state["project_id"], "root_node": root})
        except Exception as e:
            session.emit("memory", f"Запись в память пропущена: {e}", level="warn")
    final = hist[-1] if hist else {}
    state["summary"] = (f"Готово: {len(hist)} итераций, финальный job {jid}, "
                        f"объём {final.get('volume_mm3')} мм³. Артефактов: {len(state['artifacts'])}.")
    session.save(state)


def _finish(session: Session, state: dict, status: str) -> dict:
    state["status"] = status
    session.emit("done", state.get("summary") or f"Статус: {status}",
                 {"status": status, "artifacts": len(state["artifacts"])})
    session.save(state)
    return {"status": status, "session": session.id}


def start_runner(session_id: str) -> str:
    """Run the agent session. Default = in-process daemon thread (always works,
    no separate worker required). Set AI_GEL_USE_QUEUE=true to use the DB queue
    + worker instead (survives API restarts for hour-long sessions).

    A transient/incorrect DATABASE_URL must NOT prevent the agent from starting.
    """
    use_queue = os.getenv("AI_GEL_USE_QUEUE", "").lower() in ("1", "true", "yes", "on")
    if use_queue:
        url = os.getenv("AI_GEL_DATABASE_URL")
        if url:
            try:
                import psycopg
                i = str(uuid.uuid4())
                with psycopg.connect(url) as c:
                    c.execute("INSERT INTO queued_jobs(id,kind,payload) VALUES(%s,'agent',%s)",
                              (i, json.dumps({"session_id": session_id})))
                return "queued"
            except Exception as e:
                print(f"AI-GEL: agent queue unavailable ({e}); running session {session_id} in-process")
    threading.Thread(target=run_agent_session, args=(session_id,), daemon=True).start()
    return "thread"
