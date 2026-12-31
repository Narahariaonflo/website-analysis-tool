"""Convert audit HTML into PDF bytes."""

from __future__ import annotations

from io import BytesIO

from xhtml2pdf import pisa


def html_to_pdf(html: str) -> bytes:
    """Render HTML to PDF using xhtml2pdf (no external browser)."""
    buffer = BytesIO()
    status = pisa.CreatePDF(src=html, dest=buffer, encoding="utf-8")
    if status.err:
        raise RuntimeError("PDF rendering failed")
    return buffer.getvalue()