from __future__ import annotations
from pathlib import Path
from docx import Document
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from ai_gel.core.report import _FONT, _FONT_BOLD, _safe

def create_docx(path: Path, title: str, sections: list[dict]) -> Path:
    d = Document()
    d.add_heading(title, 0)
    for s in sections:
        d.add_heading(s['heading'], level=1)
        d.add_paragraph(s['text'])
    d.save(path)
    return path

def read_docx(path: Path) -> str:
    return '\n'.join(p.text for p in Document(path).paragraphs if p.text)

def create_pdf(path: Path, title: str, text: str) -> Path:
    c = Canvas(str(path), pagesize=A4)
    y = 800
    c.setFont(_FONT_BOLD, 16)
    c.drawString(45, y, _safe(title))
    y -= 30
    c.setFont(_FONT, 10)
    for line in text.splitlines():
        if y < 45:
            c.showPage()
            y = 800
            c.setFont(_FONT, 10)
        c.drawString(45, y, _safe(line[:120]))
        y -= 14
    c.save()
    return path

def read_pdf(path: Path) -> str:
    return '\n'.join(page.extract_text() or '' for page in PdfReader(str(path)).pages)
