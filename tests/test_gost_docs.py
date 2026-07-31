"""ГОСТ (ЕСКД) шаблоны документов: реестр, docx/pdf-генерация, REST-эндпоинты."""
import re

import pytest
from docx import Document

from ai_gel.tools.documents import read_docx, read_pdf
from ai_gel.tools.gost_docs import (GOST_TEMPLATES, create_gost_docx, create_gost_pdf,
                                    draw_gost_frame, template_sections)

TEMPLATES = sorted(GOST_TEMPLATES)


def test_templates_registry_contract():
    assert TEMPLATES == ["calculation_report", "explanatory_note", "specification", "test_report"]
    for key, tpl in GOST_TEMPLATES.items():
        assert tpl.key == key and tpl.title and tpl.doc_code
        assert len(tpl.sections) >= 4
        structural = [h for h, s, _ in tpl.sections if s]
        assert structural, f"{key}: должен быть хотя бы один структурный элемент (ВВЕДЕНИЕ/ЗАКЛЮЧЕНИЕ…)"


def test_template_sections_have_hints():
    tpl, sections = template_sections("specification")
    assert sections[0]["heading"] == "ВВЕДЕНИЕ" and sections[0]["structural"] is True
    assert all(s["text"].strip() for s in sections)          # подсказки-заполнители не пустые


@pytest.mark.parametrize("key", TEMPLATES)
def test_gost_docx_full_template(tmp_path, key):
    tpl, sections = template_sections(key)
    p = create_gost_docx(tmp_path / f"{key}.docx", title=tpl.title, sections=sections,
                         product_name="Деталь тестовая Д10", designation="AGEL-TEST-001")
    assert p.stat().st_size > 5000
    d = Document(str(p))
    sec = d.sections[0]
    # ГОСТ 2.105-2019: поля 20/10/15/20 мм, шрифт Times New Roman 14, интервал 1.5
    assert round(sec.left_margin.mm) == 20 and round(sec.right_margin.mm) == 10
    assert round(sec.bottom_margin.mm) == 20
    st = d.styles["Normal"]
    assert st.font.name == "Times New Roman" and st.font.size.pt == 14
    assert abs(st.paragraph_format.line_spacing - 1.5) < 0.01
    # основная надпись — только на первом листе, краткая — на остальных
    assert sec.different_first_page_header_footer is True
    stamp = sec.first_page_footer.tables[0]
    stamp_text = "\n".join(c.text for r in stamp.rows for c in r.cells)
    for needle in ("Разработ.", "Н.контр.", "AGEL-TEST-001", "Лист 1", "Деталь тестовая"):
        assert needle in stamp_text, needle
    assert len(sec.footer.tables) == 1
    body = "\n".join(par.text for par in d.paragraphs)
    assert tpl.title.upper() in body
    for h, structural, _ in tpl.sections:
        assert (h.upper() if structural else h) in body
    assert "⬛" not in read_docx(p)  # ничего не сломалось при чтении


def test_gost_pdf_multipage_and_stamp(tmp_path):
    sections = [{"heading": f"{i} Раздел", "structural": False,
                 "text": "Текст раздела с техническими требованиями. " * 12}
                for i in range(1, 15)] + [{"heading": "ЗАКЛЮЧЕНИЕ", "structural": True, "text": "Итоги."}]
    p = create_gost_pdf(tmp_path / "note.pdf", title="Пояснительная записка", sections=sections,
                        product_name="Втулка Д40", designation="AGEL-TST-ПЗ.07")
    from pypdf import PdfReader
    pages = len(PdfReader(str(p)).pages)
    assert pages >= 2
    txt = read_pdf(p)
    assert "Лист 1" in txt and f"Листов {pages}" in txt      # честный подсчёт листов (двухпроходовая отрисовка)
    assert "AGEL-TST-ПЗ.07" in txt and "Разработ." in txt
    assert "ЗАКЛЮЧЕНИЕ" in txt


def test_gost_rest_endpoints(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("AI_GEL_WORKSPACE", str(tmp_path))
    import ai_gel.core.runtime, ai_gel.core.security
    importlib.reload(ai_gel.core.runtime)      # синглтоны — против scratch-workspace
    importlib.reload(ai_gel.core.security)
    import ai_gel.api.main
    importlib.reload(ai_gel.api.main)
    try:
        from fastapi.testclient import TestClient
        cl = TestClient(ai_gel.api.main.app)
        r = cl.get("/v1/tools/documents/gost/templates")
        assert r.status_code == 200 and set(r.json()["templates"]) == set(TEMPLATES)
        r = cl.post("/v1/tools/documents/gost", json={
            "filename": "tz_demo", "template": "specification", "fmt": "docx",
            "product_name": "Корпус датчика", "designation": "AGEL-UI-ТЗ.01"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["template"] == "specification"
        r2 = cl.get(body["artifact"])
        assert r2.status_code == 200 and len(r2.content) > 5000
        r = cl.post("/v1/tools/documents/gost", json={
            "filename": "pz_demo", "template": "explanatory_note", "fmt": "pdf"})
        assert r.status_code == 200 and cl.get(r.json()["artifact"]).status_code == 200
        # неизвестный шаблон и опасное имя файла — предсказуемые 422
        assert cl.post("/v1/tools/documents/gost",
                       json={"filename": "x", "template": "nope"}).status_code == 422
        assert cl.post("/v1/tools/documents/gost",
                       json={"filename": "../evil", "template": "specification"}).status_code == 422
    finally:
        monkeypatch.undo()
        importlib.reload(ai_gel.core.runtime)  # вернуть дефолтный workspace остальным тестам
        importlib.reload(ai_gel.core.security)
        importlib.reload(ai_gel.api.main)
