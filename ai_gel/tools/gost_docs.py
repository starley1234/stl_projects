"""Российские (ЕСКД) шаблоны документов: ГОСТ 2.104-2019 основная надпись,
ГОСТ 2.105-2019 оформление текстовых документов.

Два генератора поверх python-docx и reportlab:

  create_gost_docx(...)  — A4, поля 20/10/15/20 мм, Times New Roman 14 пт,
                           полуторный интервал, выравнивание по ширине,
                           красная строка 12,5 мм. Основная надпись (форма 1)
                           в нижнем колонтитуле первого листа, краткий штамп
                           (форма 2, «Лист N») — на последующих листах.
  create_gost_pdf(...)   — рамка 20/5/5/5 мм + основная надпись линиями
                           (185×55 мм) на каждом листе, кириллический шрифт.

GOST_TEMPLATES — типовые структуры (спецификация ТЗ, пояснительная записка,
отчёт об испытаниях, отчёт о расчёте) с русскими подсказками-заполнителями:
docx по шаблону получается сразу с правильными структурными заголовками
(РЕФЕРАТ, СОДЕРЖАНИЕ, ВВЕДЕНИЕ, ЗАКЛЮЧЕНИЕ — прописными, по центру).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

from ai_gel.core.report import _FONT, _FONT_BOLD, _safe


# ----------------------------------------------------------------- шаблоны
@dataclass
class GostTemplate:
    key: str
    title: str                      # наименование документа
    doc_code: str                   # код вида документа (ТЗ, ПЗ, ОИ, ОР)
    note: str
    # (заголовок, является ли структурным элементом [прописными по центру], подсказка)
    sections: list[tuple[str, bool, str]] = field(default_factory=list)


GOST_TEMPLATES: dict[str, GostTemplate] = {
    "specification": GostTemplate(
        key="specification", title="Техническое задание", doc_code="ТЗ",
        note="Состав разделов близок к ГОСТ 19.201 / практике ЕСКД для ТЗ на изделие.",
        sections=[
            ("ВВЕДЕНИЕ", True, "Основание для разработки, наименование и условное обозначение изделия, источники."),
            ("1 Назначение и область применения", False, "Функциональное назначение изделия; где и кем эксплуатируется."),
            ("2 Технические требования", False, "Требования к конструкции (габариты, масса, материалы), "
                                                "к показателям (прочность, ресурс), к условиям эксплуатации (температура, влажность)."),
            ("3 Требования к документации", False, "Перечень документов: чертежи (ГОСТ 2.109), спецификации (ГОСТ 2.106), ПЗ, результаты расчётов."),
            ("4 Порядок контроля и приёмки", False, "Виды испытаний, критерии приёмки, ссылки на методики контроля."),
        ]),
    "explanatory_note": GostTemplate(
        key="explanatory_note", title="Пояснительная записка", doc_code="ПЗ",
        note="Структурные элементы по ГОСТ 2.105-2019, п. 5.",
        sections=[
            ("РЕФЕРАТ", True, "Краткая характеристика: объём документа, число листов/таблиц/приложений, суть разработки."),
            ("СОДЕРЖАНИЕ", True, "Перечень разделов с номерами листов (заполняется по готовому документу)."),
            ("ВВЕДЕНИЕ", True, "Основание, цель и задачи разработки."),
            ("1 Описание конструкции", False, "Состав изделия, принцип действия, основные узлы и материалы."),
            ("2 Расчёты и обоснование решений", False, "Выбор параметров; ссылки на расчёты (thermal/coil/coax/flow3d) и их верификацию."),
            ("ЗАКЛЮЧЕНИЕ", True, "Итоги: соответствие ТЗ, что проверено, ограничения."),
            ("ПЕРЕЧЕНЬ ССЫЛОК", True, "ГОСТы, стандарты организации, источники данных."),
        ]),
    "test_report": GostTemplate(
        key="test_report", title="Отчёт об испытаниях", doc_code="ОИ",
        note="Близко к ГОСТ 15.109/ГОСТ Р 57273; таблица результатов — обязательный атрибут.",
        sections=[
            ("1 Объект испытаний", False, "Наименование, обозначение, серийный номер образца."),
            ("2 Средства и условия испытаний", False, "Оборудование, оснастка, условия окружающей среды."),
            ("3 Методика", False, "Программа и методика испытаний, допуски."),
            ("4 Результаты", False, "Таблица: параметр | требование | измерено | вывод."),
            ("ЗАКЛЮЧЕНИЕ", True, "Образец выдержал/не выдержал испытания по перечню пунктов."),
        ]),
    "calculation_report": GostTemplate(
        key="calculation_report", title="Отчёт о расчёте", doc_code="ОР",
        note="Для расчётов CAE лаборатории (thermal / coil / coax / flow3d / OpenFOAM / GetDP): "
             "обязательны исходные данные, модель, верификация против аналитического решения.",
        sections=[
            ("1 Исходные данные", False, "Геометрия, материалы, граничные условия, допущения."),
            ("2 Расчётная модель", False, "Постановка: уравнения, сетка, схемы, критерии сходимости."),
            ("3 Результаты расчёта", False, "Численные результаты: поля, интегральные характеристики, таблицы."),
            ("4 Верификация", False, "Сравнение с аналитическим/независимым решением: величины и погрешность в %; "
                                     "вывод о достоверности (критерий ≤ порога)."),
            ("ЗАКЛЮЧЕНИЕ", True, "Результаты могут/не могут использоваться для принятия решений; ограничения."),
        ]),
}


def template_sections(key: str) -> tuple[GostTemplate, list[dict]]:
    """Шаблон → список секций create_docx-формата с подсказками-заполнителями."""
    tpl = GOST_TEMPLATES[key]
    return tpl, [{"heading": h, "structural": st, "text": txt} for h, st, txt in tpl.sections]


# ------------------------------------------------------------- docx-низкоуровень
def _set_fixed_layout(table) -> None:
    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout"); layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)


def _cell_text(cell, text: str, size_pt: float = 8, bold: bool = False,
               align=WD_ALIGN_PARAGRAPH.CENTER) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    run = p.add_run(text)
    run.font.size = Pt(size_pt)
    run.font.name = "Times New Roman"
    run.font.bold = bold
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0


def _row_exact(row, mm: float) -> None:
    tr = row._tr
    trPr = tr.get_or_add_trPr()
    trHeight = OxmlElement("w:trHeight")
    trHeight.set(qn("w:val"), str(int(Mm(mm).twips)))
    trHeight.set(qn("w:hRule"), "exact")
    trPr.append(trHeight)


def _styling_base(d: Document) -> None:
    """Поля и базовый стиль по ГОСТ 2.105-2019."""
    for sec in d.sections:
        sec.page_width, sec.page_height = Mm(210), Mm(297)
        sec.left_margin, sec.right_margin = Mm(20), Mm(10)
        sec.top_margin, sec.bottom_margin = Mm(15), Mm(20)
        sec.footer_distance = Mm(8)
    st = d.styles["Normal"]
    st.font.name = "Times New Roman"
    st.font.size = Pt(14)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    pf = st.paragraph_format
    pf.line_spacing = 1.5
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.first_line_indent = Mm(12.5)
    pf.space_after = Pt(0)


def _stamp_first_page(footer, frames: dict) -> None:
    """Основная надпись форма 1 (185×55) в колонтитуле первого листа."""
    frames = dict(frames)
    t = footer.add_table(rows=8, cols=7, width=Mm(180))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.style = "Table Grid"
    _set_fixed_layout(t)
    widths = [17, 7, 17, 17, 5, 17, 100]  # подписные колонки + широкое наименование
    # --- строки подписей (5 × 7 мм): Разработ./Пров./Т.контр./Н.контр./Утв.
    roles = ["Разработ.", "Пров.", "Т.контр.", "Н.контр.", "Утв."]
    for i, role in enumerate(roles):
        r = t.rows[i]; _row_exact(r, 7)
        _cell_text(r.cells[0], role, 7, align=WD_ALIGN_PARAGRAPH.LEFT)
        _cell_text(r.cells[1], "")
        _cell_text(r.cells[2], frames.get(f"{role}_name") if frames.get(f"{role}_name") else frames.get("signatures", {}).get(role, ""), 8)
        _cell_text(r.cells[3], "", 8)                    # подпись
        _cell_text(r.cells[4], "", 8)                    # дата
        if i == 0:
            name = r.cells[6].merge(t.rows[3].cells[6])
            _cell_text(name, frames.get("product_name", ""), 10, bold=True)
            doc = t.rows[4].cells[6]
            _cell_text(doc, frames.get("doc_name", ""), 10, bold=True)
    # --- строки обозначения/литературы/листов
    r = t.rows[5]; _row_exact(r, 10)
    _cell_text(r.cells[0], "Изм.", 7); _cell_text(r.cells[1], "Лист", 7)
    _cell_text(r.cells[2], "№ докум.", 7); _cell_text(r.cells[3], "Подп.", 7); _cell_text(r.cells[4], "Дата", 7)
    des = r.cells[5].merge(t.rows[7].cells[5])
    _cell_text(des, frames.get("designation", ""), 9, bold=True)
    r = t.rows[6]; _row_exact(r, 5)
    lit = r.cells[0].merge(r.cells[4])
    _cell_text(lit, "Лит.", 7)
    r = t.rows[7]; _row_exact(r, 5)
    _cell_text(r.cells[0], frames.get("litera", ""), 8)
    mass = r.cells[1]; _cell_text(mass, "Масса", 7)
    scale = r.cells[2].merge(r.cells[4])
    _cell_text(scale, f"Масштаб {frames.get('scale', '—')}", 7)
    # --- строка организации + лист/листов
    org = t.rows[5].cells[6].merge(t.rows[6].cells[6])
    _cell_text(org, frames.get("org", ""), 9)
    sheets = t.rows[7].cells[6]
    _cell_text(sheets, f"Лист {frames.get('sheet', 1)}   Листов {frames.get('sheets', 1)}", 8)
    # ширины
    for row in t.rows:
        for idx, w in enumerate(widths[:6]):
            row.cells[idx].width = Mm(w)
    for row in t.rows:
        row.cells[-1].width = Mm(100)


def _stamp_other_pages(footer, designation: str) -> None:
    """Краткий штамп форма 2 для последующих листов."""
    t = footer.add_table(rows=2, cols=5, width=Mm(180))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.style = "Table Grid"
    _set_fixed_layout(t)
    r = t.rows[0]; _row_exact(r, 7)
    for c, txt in zip(r.cells, ["Изм.", "Лист", "№ докум.", "Подп.", "Дата"]):
        _cell_text(c, txt, 7)
    r = t.rows[1]; _row_exact(r, 7)
    des = r.cells[0].merge(r.cells[4])
    _cell_text(des, f"{designation}   —   Лист ", 8)


def create_gost_docx(path: Path, *, title: str, sections: list[dict],
                     product_name: str = "", designation: str = "",
                     org: str = "AI-GEL — генеративная инженерная лаборатория",
                     doc_name: str | None = None, sheets: int = 1) -> Path:
    """Текстовый документ по ГОСТ 2.105 с основной надписью по ГОСТ 2.104."""
    d = Document()
    _styling_base(d)
    sec = d.sections[0]
    sec.different_first_page_header_footer = True
    frames = {"product_name": product_name or title, "doc_name": doc_name or title,
              "designation": designation, "org": org, "sheets": sheets}
    _stamp_first_page(sec.first_page_footer, frames)
    _stamp_other_pages(sec.footer, designation)

    def head(text: str, structural: bool, level: int = 1) -> None:
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if structural else WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.first_line_indent = Mm(0)
        p.paragraph_format.space_before = Pt(12 if structural else 8)
        run = p.add_run(text.upper() if structural else text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(14)
        run.font.bold = True

    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Mm(0)
    run = p.add_run(title.upper())
    run.font.bold = True
    run.font.size = Pt(14)
    run.font.name = "Times New Roman"

    for s in sections:
        head(s["heading"], bool(s.get("structural")))
        for para in str(s["text"]).split("\n"):
            if para.strip():
                d.add_paragraph(para.strip())
    d.save(path)
    return path


# ----------------------------------------------------------------- pdf
def draw_gost_frame(c, *, product_name: str, doc_name: str, designation: str,
                    org: str, sheet: int, sheets: int) -> None:
    """Рамка по ГОСТ 2.301 + основная надпись (упрощённая форма 1) — 185×55 мм."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm as MM
    W, H = A4
    c.setLineWidth(0.8)
    c.rect(20 * MM, 5 * MM, W - 25 * MM, H - 10 * MM)       # рамка 20/5/5/5 мм
    x0, y0 = 20 * MM, 5 * MM
    fw, fh = 185 * MM, 55 * MM
    c.rect(x0, y0, fw, fh)
    hs = [7, 7, 7, 7, 7, 10, 5, 5]                          # строки штампа, сумма 55
    y = y0
    for h in hs[:-1]:
        y += h
        c.line(x0, y, x0 + fw, y)
    for x in [17, 24, 41, 58, 63]:                          # колонки подписей
        c.line(x0 + x * MM, y0 + 10 * MM, x0 + x * MM, y0 + 45 * MM)
    c.line(x0 + 63 * MM, y0, x0 + 63 * MM, y0 + fh)
    c.line(x0 + 120 * MM, y0, x0 + 120 * MM, y0 + 15 * MM)

    def txt(x_mm: float, y_mm: float, s: str, size: float = 6.5, bold: bool = False) -> None:
        c.setFont(_FONT_BOLD if bold else _FONT, size)
        c.drawString(x0 + x_mm * MM, y0 + y_mm * MM, _safe(s))

    y = 47.5
    for role in ["Утв.", "Н.контр.", "Т.контр.", "Пров.", "Разработ."]:
        txt(1, y, role, 6); y -= 7
    txt(1, 9, "Изм.", 6); txt(17.5, 9, "Лист", 6); txt(24.5, 9, "№ докум.", 6)
    txt(41.5, 9, "Подп.", 6); txt(58.5, 9, "Дата", 6)
    txt(17.5, 2, "Лит.", 6); txt(27, 2, "Масса", 6); txt(41.5, 2, "Масштаб", 6)
    c.setFont(_FONT_BOLD, 11)
    c.drawCentredString(x0 + (63 + 122) * MM / 2, y0 + 36 * MM, _safe(product_name)[:44])
    c.drawCentredString(x0 + (63 + 122) * MM / 2, y0 + 21 * MM, _safe(doc_name)[:44])
    c.setFont(_FONT, 9)
    c.drawCentredString(x0 + (63 + 185) * MM / 2, y0 + 7 * MM, _safe(designation)[:40])
    txt(122, 9, f"Лист {sheet}", 7)
    txt(122, 2, f"Листов {sheets}", 7)
    # организация — над штампом, внутри рамки (не упираясь в край листа)
    c.setFont(_FONT, 7)
    c.drawRightString(x0 + fw - 2 * MM, y0 + fh + 3 * MM, _safe(org)[:70])


def _gost_pdf_render(c, *, title: str, sections: list[dict], product_name: str,
                     doc_name: str, designation: str, org: str, sheets: int) -> int:
    """Один проход отрисовки; возвращает фактическое число листов."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm as MM
    W, H = A4
    sheet = 1
    draw_gost_frame(c, product_name=product_name, doc_name=doc_name,
                    designation=designation, org=org, sheet=sheet, sheets=sheets)
    x, y = 24 * MM, H - 20 * MM
    maxw = W - 33 * MM

    def new_page() -> None:
        nonlocal sheet, y
        c.showPage(); sheet += 1; y = H - 20 * MM
        draw_gost_frame(c, product_name=product_name, doc_name=doc_name,
                        designation=designation, org=org, sheet=sheet, sheets=sheets)

    def put(line: str, size: int, bold: bool, center: bool, gap_mm: float) -> None:
        nonlocal y
        if y < 62 * MM:
            new_page()
        c.setFont(_FONT_BOLD if bold else _FONT, size)
        s = _safe(line)
        if center:
            c.drawCentredString(x + maxw / 2, y, s[:90])
            y -= gap_mm * MM
            return
        for part in _wrap(c, s, size, bold, maxw):
            if y < 62 * MM:
                new_page()
                c.setFont(_FONT_BOLD if bold else _FONT, size)
            c.drawString(x, y, part)
            y -= gap_mm * MM

    put(title.upper(), 14, True, True, 9)
    for sct in sections:
        structural = bool(sct.get("structural"))
        heading = str(sct["heading"])
        put(heading.upper() if structural else heading, 12, True, structural, 7)
        for para in str(sct["text"]).split("\n"):
            if para.strip():
                put(para.strip(), 11, False, False, 6.2)
    return sheet


def create_gost_pdf(path: Path, *, title: str, sections: list[dict],
                    product_name: str = "", designation: str = "",
                    org: str = "AI-GEL — генеративная инженерная лаборатория",
                    doc_name: str | None = None) -> Path:
    """PDF с рамкой и основной надписью на каждом листе.

    Число листов в штампе честное: два прохода — первый в память считает
    листы, второй пишет файл с истинным «Листов N».
    """
    import io
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas

    common = dict(title=title, sections=sections, product_name=product_name or title,
                  doc_name=doc_name or title, designation=designation, org=org)
    probe = Canvas(io.BytesIO(), pagesize=A4)
    total = _gost_pdf_render(probe, sheets=999999, **common)
    probe.save()
    c = Canvas(str(path), pagesize=A4)
    _gost_pdf_render(c, sheets=total, **common)
    c.save()
    return path


def _wrap(c, s: str, size: int, bold: bool, maxw: float) -> list[str]:
    """Перенос строк по ширине (reportlab stringWidth)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    font = _FONT_BOLD if bold else _FONT
    words, lines, cur = s.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if stringWidth(trial, font, size) <= maxw:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]
