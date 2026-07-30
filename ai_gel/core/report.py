from __future__ import annotations
import os
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

_FONT = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"
_UNICODE_READY = False

def _register_unicode_font() -> None:
    """Standard PDF fonts are latin-1 only, so Cyrillic job names and logs render
    as ■■■■. Register a TrueType font when the host provides one; the Docker
    image ships fonts-dejavu-core for exactly this."""
    global _FONT, _FONT_BOLD, _UNICODE_READY
    candidates = [os.getenv("AI_GEL_REPORT_FONT", ""),
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                  "/usr/share/fonts/dejavu/DejaVuSans.ttf",
                  "C:/Windows/Fonts/arial.ttf"]
    for path in candidates:
        if path and Path(path).is_file():
            try:
                from reportlab.pdfbase import pdfmetrics
                from reportlab.pdfbase.ttfonts import TTFont
                pdfmetrics.registerFont(TTFont("AIGelSans", path))
                bold = {"DejaVuSans.ttf": "DejaVuSans-Bold.ttf", "arial.ttf": "arialbd.ttf"}
                bold_path = str(Path(path).with_name(bold.get(Path(path).name, "")))
                if bold_path != path and Path(bold_path).is_file():
                    pdfmetrics.registerFont(TTFont("AIGelSans-Bold", bold_path))
                    _FONT_BOLD = "AIGelSans-Bold"
                else:
                    _FONT_BOLD = "AIGelSans"
                _FONT = "AIGelSans"
                _UNICODE_READY = True
                return
            except Exception:
                return

_register_unicode_font()

def _safe(text: object) -> str:
    s = str(text)
    if _UNICODE_READY:
        return s
    try:
        s.encode("latin-1")
        return s
    except UnicodeEncodeError:
        return s.encode("ascii", "replace").decode("ascii")

class _Report:
    def __init__(self, c: canvas.Canvas) -> None:
        self.c = c
        self.y = A4[1] - 18 * mm
    def line(self, text: str, font: str | None = None, size: int = 9, indent: float = 18) -> None:
        if self.y < 20 * mm:
            self.c.showPage()
            self.y = A4[1] - 18 * mm
        self.c.setFont(font or _FONT, size)
        self.c.drawString(indent * mm, self.y, _safe(text))
        self.y -= (size + 2.5) * mm * 1.15

def make_pdf(path: Path, title: str, metrics: dict, notes: str, preview: Path | None) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(_safe(title))
    r = _Report(c)
    r.line("AI-GEL — Engineering validation report", _FONT_BOLD, 15)
    r.y -= 4 * mm
    r.line(title, _FONT, 10)
    r.y -= 3 * mm
    r.line("Geometry validation", _FONT_BOLD, 11)
    for k, v in metrics.items():
        r.line(f"{k}: {v}", _FONT, 9, 22)
    r.y -= 3 * mm
    r.line("Build log", _FONT_BOLD, 11)
    for line in notes.replace("\x00", "").splitlines()[-24:]:
        r.line(line[:140], _FONT, 7)
    if preview and preview.exists():
        if r.y < 130 * mm:
            c.showPage()
            r.y = A4[1] - 18 * mm
        c.drawImage(str(preview), 18 * mm, 18 * mm, width=150 * mm, height=107 * mm,
                    preserveAspectRatio=True, anchor="sw")
    c.showPage()
    c.save()
