from __future__ import annotations
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

def make_pdf(path: Path, title: str, metrics: dict, notes: str, preview: Path | None) -> None:
    c = canvas.Canvas(str(path), pagesize=A4); width, height = A4; y = height - 18*mm
    c.setTitle(title); c.setFont("Helvetica-Bold", 16); c.drawString(18*mm,y,"AI-GEL — Engineering validation report"); y -= 12*mm
    c.setFont("Helvetica", 10); c.drawString(18*mm,y,title); y -= 9*mm
    c.setFont("Helvetica-Bold",11); c.drawString(18*mm,y,"Geometry validation"); y -= 6*mm
    c.setFont("Helvetica",9)
    for k,v in metrics.items(): c.drawString(22*mm,y,f"{k}: {v}"); y -= 5*mm
    y -= 3*mm; c.setFont("Helvetica-Bold",11); c.drawString(18*mm,y,"Build log"); y -= 6*mm; c.setFont("Helvetica",7)
    for line in notes.replace("\x00", "").splitlines()[-16:]: c.drawString(18*mm,y,line[:145]); y -= 3.6*mm
    if preview and preview.exists():
        c.drawImage(str(preview), 18*mm, 18*mm, width=150*mm, height=107*mm, preserveAspectRatio=True, anchor='sw')
    c.showPage(); c.save()
