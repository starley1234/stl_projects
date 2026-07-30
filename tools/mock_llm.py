#!/usr/bin/env python3
"""Deterministic OpenAI-compatible LLM/VLM/embedding server for AI-GEL testing.

Endpoints: GET /v1/models, POST /v1/chat/completions, POST /v1/embeddings.
No external dependencies — pure stdlib. The 'model' is engineering-flavoured:
it generates parametric wall-bracket designs from briefs, audits preview
images structurally, and serves the same hashed embeddings AI-GEL falls back to.

Usage:  python3 tools/mock_llm.py [--port 8321]
Then register in AI-GEL: POST /v1/providers {"name":"mock","kind":"openai_compatible",
"base_url":"http://127.0.0.1:8321/v1","is_default":true,"default_model":"mock-engineer"}
"""
from __future__ import annotations
import argparse, json, re, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ai_gel.memory.embedding import fallback_embedding
from ai_gel.agent_templates import (WALL_BRACKET_SCAD, bracket_parameters, minimum_volume_mm3,
                                    freecad_bracket_script)

MODEL = "mock-engineer"


def _numbers(text: str, pattern: str, default: float) -> float:
    m = re.search(pattern, text, re.IGNORECASE)
    return float(m.group(1)) if m else float(default)


def _design_json(prompt: str) -> dict:
    load = _numbers(prompt, r"(\d+(?:\.\d+)?)\s*(?:Н\b|N\b|newtons?)", 60.0)
    width = _numbers(prompt, r"(?:width_mm[\"']?\s*[:=]\s*|ширин\w*\s*)(\d+(?:\.\d+)?)", 60.0)
    if '"load_n"' in prompt:
        load = _numbers(prompt, r'"load_n"\s*:\s*"?(\d+(?:\.\d+)?)"?', load)
    params = bracket_parameters(load, width)
    revision = 0
    # A real feedback object ('"feedback": {...}') means: previous variant failed,
    # thicken the plate and bump the revision counter.
    has_feedback = re.search(r'"feedback"\s*:\s*\{', prompt) is not None
    if has_feedback:
        fb = re.search(r'"revision"\s*:\s*(\d+)', prompt)
        prev_t = _numbers(prompt, r'"t"\s*:\s*(\d+(?:\.\d+)?)', params["t"])
        params["t"] = round(prev_t + 1.0, 1)
        revision = int(fb.group(1)) + 1 if fb else 1
    # Engine hint comes from the user brief inside the context JSON only —
    # the prompt boilerplate itself mentions 'freecad' in the rules text.
    brief_m = re.search(r'"brief"\s*:\s*"(.*?)"\s*,\s*"fields"', prompt, re.DOTALL)
    in_brief = (brief_m.group(1) if brief_m else "").lower()
    if "freecad" in in_brief:
        return {
            "name": "wall_bracket",
            "engine": "freecad",
            "openscad_source": freecad_bracket_script(params),
            "parameters": {},
            "assumptions": ["FreeCAD B-Rep проект: редактируемый .FCStd + STEP + STL",
                            f"Сечение под нагрузку {load} Н (эвристика t=load/25)"],
            "optimize": None,
            "revision": revision,
        }
    return {
        "name": "wall_bracket",
        "engine": "openscad",
        "openscad_source": WALL_BRACKET_SCAD,
        "parameters": params,
        "assumptions": [f"Сечение под нагрузку {load} Н (эвристика t=load/25)",
                        f"Крепёж Ø{params['hole_d']} мм, 4 точки"],
        "optimize": {"parameter": "t", "values": [3, 4, 5, 6, 7],
                     "metric": "volume_mm3", "operator": ">=",
                     "target": minimum_volume_mm3(load, width)},
        "revision": revision,
    }


_CLARIFY_BANK = {
    "load_n": {"id": "load_n", "question": "Какая максимальная рабочая нагрузка на деталь (Н)?",
               "options": [{"id": "50", "label": "до 50 Н"}, {"id": "150", "label": "50–150 Н"},
                           {"id": "400", "label": "150–400 Н"}],
               "reason": "Нагрузка определяет сечение, толщину и крепёж"},
    "material": {"id": "material", "question": "Из какого материала изготавливаем деталь?",
                 "options": [{"id": "pla", "label": "PLA — помещение"}, {"id": "petg", "label": "PETG — универсально"},
                             {"id": "abs", "label": "ABS/ASA — тепло/улица"}, {"id": "metal", "label": "Металл (ЧПУ)"}],
                 "reason": "Материал задаёт прочность, стойкость и DFM-процесс"},
}


def _clarify_json(text: str) -> str:
    """Deterministic intake: a brief with usable numbers is clear (ask nothing);
    a vague/bare brief triggers the short load/material questions."""
    m = re.search(r'"brief"\s*:\s*"(.*?)"\s*,\s*"fields"', text, re.DOTALL)
    brief = m.group(1) if m else text
    qs = []
    if not re.search(r"\d", brief):                 # no numbers anywhere → ask load
        qs.append(_CLARIFY_BANK["load_n"])
        if len(brief.strip()) < 25:                 # really terse → also material
            qs.append(_CLARIFY_BANK["material"])
    return json.dumps({"questions": qs[:2]}, ensure_ascii=False)


def _ontology_pick_json(text: str) -> str:
    """Pick the candidate with the most word overlap with the brief."""
    m = re.search(r"Candidates:\s*(\[.*\])\s*$", text, re.DOTALL)
    cards = []
    try:
        cards = json.loads(m.group(1)) if m else []
    except Exception:
        pass
    brief_m = re.search(r"Brief:\s*(.*?)\s*Candidates:", text, re.DOTALL)
    brief = (brief_m.group(1) if brief_m else text).lower()
    words = {w for w in re.findall(r"[a-zа-яё0-9]+", brief) if len(w) >= 3}
    best, best_hits = None, -1
    for c in cards:
        hay = " ".join([str(c.get("name", "")), str(c.get("category", "")),
                        str(c.get("description", "")), " ".join(c.get("tags") or [])]).lower()
        hits = sum(1 for w in words if w in hay)
        if hits > best_hits:
            best, best_hits = c, hits
    if not best:
        return json.dumps({"node_id": "", "parameters": {}, "reason": "no candidates"}, ensure_ascii=False)
    params = {p["name"]: p.get("default") for p in best.get("parameters", []) if p.get("name")}
    return json.dumps({"node_id": best.get("id", ""), "parameters": params,
                       "reason": f"mock: max word overlap with brief ({best_hits})"}, ensure_ascii=False)


def _ontology_curate_json(text: str) -> str:
    """The mock curator returns real seed-library parts matching the topic."""
    from ai_gel.ontology.library import SEED_PARTS
    topic_m = re.search(r"Topic:\s*(.+)$", text, re.DOTALL)
    topic = (topic_m.group(1) if topic_m else "").strip()
    count_m = re.search(r"library of\s+(\d+)\s+concise", text)
    count = min(8, max(1, int(count_m.group(1))) if count_m else 4)
    words = {w for w in re.findall(r"[a-zA-Zа-яё0-9]+", topic.lower()) if len(w) >= 3}
    scored = []
    for p in SEED_PARTS:
        hay = " ".join([p["name"], p["category"], p["description"], " ".join(p["tags"])]).lower()
        scored.append((sum(1 for w in words if w in hay) if words else 0, p))
    scored.sort(key=lambda t: t[0], reverse=True)
    parts = [p for s, p in scored if s > 0] or [p for _, p in scored]
    return json.dumps({"parts": parts[:count]}, ensure_ascii=False)


def _chat_answer(messages: list[dict]) -> str:
    last = messages[-1].get("content", "")
    has_image = isinstance(last, list) and any(p.get("type") == "image_url" for p in last)
    text = " ".join(p.get("text", "") for p in last) if isinstance(last, list) else str(last)
    if "RETURN_ONTOLOGY_CURATE" in text:
        return _ontology_curate_json(text)
    if "RETURN_ONTOLOGY_PICK" in text:
        return _ontology_pick_json(text)
    if "RETURN_CLARIFY" in text:
        return _clarify_json(text)
    if "RETURN_JSON_DESIGN" in text:
        return json.dumps(_design_json(text), ensure_ascii=False)
    if has_image or "visual-audit" in text:
        return json.dumps({
            "pass": True,
            "observations": ["Рендер читается: замкнутое тело, крепёжные отверстия симметричны",
                             "Габариты визуально соответствуют ТЗ (оценка по одному виду)"],
            "risks": ["Один изометрический рендер не заменяет замеры; проверить проекции и STL-метрики"],
            "confidence": 0.62}, ensure_ascii=False)
    if "Fill missing engineering fields" in text:
        m = re.search(r"\[.*?\]", text, re.DOTALL)
        keys = []
        try:
            keys = json.loads(m.group(0)) if m else []
        except Exception:
            pass
        load = _numbers(text, r"(\d+)\s*(?:Н\b|N\b)", 60.0)
        out = {}
        for k in keys:
            out[k] = {"material": "petg", "load_n": load, "mounting": "bolts",
                      "environment": "indoor", "manufacturing": "fdm"}.get(k, "unknown")
        return json.dumps(out, ensure_ascii=False)
    if text.strip() == "ping":
        return "pong"
    kws = re.findall(r"[A-Za-zА-Яа-яЁё]{4,}", text)[:5]
    return ("Инженерная сводка (mock): ключевые термины — " + ", ".join(kws) +
            ". Рекомендую зафиксировать материал/нагрузки, затем построить параметрическую модель, "
            "проверить сетку (watertight), выполнить DFM и только после этого считать FEA.")


class Handler(BaseHTTPRequestHandler):
    server_version = "MockLLM/1.0"
    def log_message(self, *a):
        pass
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path.startswith("/v1/models"):
            self._json({"object": "list", "data": [{"id": MODEL, "object": "model"}]})
        else:
            self._json({"error": "not found"}, 404)
    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)
        if self.path.startswith("/v1/chat/completions"):
            t0 = time.time()
            text = _chat_answer(body.get("messages", []))
            return self._json({"id": "chatcmpl-mock", "object": "chat.completion",
                               "model": body.get("model", MODEL),
                               "choices": [{"index": 0, "finish_reason": "stop",
                                            "message": {"role": "assistant", "content": text}}],
                               "usage": {"prompt_tokens": 100, "completion_tokens": len(text.split()),
                                         "total_tokens": 100 + len(text.split()),
                                         "mock_latency_ms": int((time.time() - t0) * 1000)}})
        if self.path.startswith("/v1/embeddings"):
            inp = body.get("input", "")
            items = inp if isinstance(inp, list) else [inp]
            return self._json({"object": "list",
                               "data": [{"object": "embedding", "index": i,
                                         "embedding": fallback_embedding(str(t))} for i, t in enumerate(items)],
                               "model": body.get("model", MODEL)})
        self._json({"error": "not found"}, 404)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8321)
    a = ap.parse_args()
    print(f"mock LLM on http://127.0.0.1:{a.port}/v1  (models, chat, embeddings)")
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
