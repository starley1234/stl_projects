from __future__ import annotations
import json, re
from pathlib import Path
from ai_gel.providers.service import ProviderService


def _extract_json(text: str) -> dict | None:
    """Best-effort JSON object extraction from an LLM answer."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except Exception:
        return None


def audit_render(image: Path, requirements: str, provider_id: str | None = None,
                 model: str | None = None) -> dict:
    """VLM visual audit of a CAD render against requirements (no dimensional claim)."""
    prompt = ('You are an engineering visual-audit assistant. Inspect this CAD render against requirements. '
              'Return JSON only: {"pass": boolean, "observations": [string], "risks": [string], "confidence": 0..1}. '
              'Visual review cannot claim dimensional or simulation validation. Requirements: ' + requirements)
    try:
        r = ProviderService().chat([{'role': 'user', 'content': prompt}], provider_id, model, [image.read_bytes()])
        try:
            return {'status': 'completed', 'audit': json.loads(r['text']), **{k: r[k] for k in ('provider', 'model', 'usage')}}
        except json.JSONDecodeError:
            return {'status': 'completed_unstructured', 'audit': r['text'], **{k: r[k] for k in ('provider', 'model', 'usage')}}
    except Exception as e:
        return {'status': 'not_run', 'reason': str(e)}


_DESC_PROMPT = """You are AI-GEL's reverse-engineering CAD engineer. Analyse the image of a mechanical part and \
reverse-engineer a parametric CAD model for it.

Return ONE JSON object only (no prose, no markdown fences) with exactly these keys:
{
  "name": short part name,
  "description": "подробное инженерное описание (на русском): что это, назначение, форма",
  "shape_summary": "кратко: форма (напр. L-кронштейн, цилиндр с фланцем)",
  "estimated_dimensions_mm": {"width": number, "depth": number, "height": number},
  "features": ["список конструктивных элементов: отверстия, рёбра, буртики..."],
  "material_guess": "предполагаемый материал",
  "manufacturing_guess": "fdm | cnc | molding",
  "engine": "openscad" | "freecad",
  "cad_source": "self-contained CAD source, units = mm, watertight. openscad → plain CSG (no libs); freecad → Python Part script that creates `doc` via App.newDocument and adds a Part::Feature with obj.Shape",
  "parameters": {"param": value},
  "assumptions": ["явные допущения и оценка погрешности"],
  "confidence": 0.0..1.0,
  "clarifying_questions": ["что осталось неясным из изображения"]
}
Rules: units are millimetres; do not invent precise dimensions you cannot justify — estimate and list them in assumptions; the cad_source must build headless without external assets."""


def describe_part(image: Path, notes: str = "", provider_id: str | None = None,
                  model: str | None = None) -> dict:
    """VLM reverse-engineering: image → structured engineering description + draft CAD source.

    Never raises on LLM unavailability: returns ``status='not_run'`` with a reason,
    so callers can degrade gracefully (the rest of the pipeline keeps working).
    """
    prompt = _DESC_PROMPT + ("\nДополнительные заметки пользователя: " + notes if notes and notes.strip() else "")
    try:
        r = ProviderService().chat([{'role': 'user', 'content': prompt}], provider_id, model, [image.read_bytes()])
    except Exception as e:
        return {'status': 'not_run', 'reason': str(e)[:400]}
    data = _extract_json(r['text'])
    if not data:
        return {'status': 'completed_unstructured', 'description_text': r['text'],
                **{k: r[k] for k in ('provider', 'model', 'usage')}}
    # Normalise engine + ensure cad_source present.
    engine = str(data.get('engine', 'openscad')).lower()
    if engine not in ('openscad', 'freecad'):
        engine = 'openscad'
    data['engine'] = engine
    data.setdefault('parameters', {})
    data.setdefault('assumptions', [])
    data.setdefault('clarifying_questions', [])
    return {'status': 'completed', **{k: r[k] for k in ('provider', 'model', 'usage')}, 'spec': data}


def compare_images(built_image: Path, reference_image: Path, brief: str,
                   provider_id: str | None = None, model: str | None = None) -> dict:
    """VLM side-by-side check of a built render vs the source reference image.

    Used as the validation step of image-based reconstruction: does the model we
    built match the photo the user uploaded?
    """
    prompt = ('You are an engineering visual-QC assistant. Compare these two images: the FIRST is the source '
              'reference (a photo/drawing of the desired part), the SECOND is a CAD render AI-GEL built from it. '
              'Return JSON only: {"match": boolean, "matching_features": [string], "missing_or_wrong": [string], '
              '"confidence": 0..1, "suggested_fix": string}. Target description: ' + (brief or '')[:1000])
    try:
        r = ProviderService().chat([{'role': 'user', 'content': prompt}], provider_id, model,
                                   [reference_image.read_bytes(), built_image.read_bytes()])
        try:
            return {'status': 'completed', 'audit': json.loads(r['text']),
                    **{k: r[k] for k in ('provider', 'model', 'usage')}}
        except json.JSONDecodeError:
            return {'status': 'completed_unstructured', 'audit': r['text'],
                    **{k: r[k] for k in ('provider', 'model', 'usage')}}
    except Exception as e:
        return {'status': 'not_run', 'reason': str(e)[:400]}
