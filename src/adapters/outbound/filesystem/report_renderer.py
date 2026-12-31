"""Local report renderer adapter."""

from __future__ import annotations

from typing import Optional

from adapters.outbound.filesystem.audit_report_fonts import audit_font_css
from adapters.outbound.filesystem.audit_report_html_renderer import render_audit_html
from adapters.outbound.filesystem.audit_report_markdown_renderer import render_audit_markdown
from adapters.outbound.filesystem.html_to_pdf import html_to_pdf
from application.reporting.audit_report_composition import compose_audit_report
from domain.entities.analysis_run import AnalysisRun
from domain.exceptions.errors import ValidationError
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.report_renderer import ReportRendererPort


class SimpleReportRenderer(ReportRendererPort):
    """Render deterministic HTML, Markdown, and PDF audit reports."""

    def __init__(
        self,
        affected_url_sample_size: int = 5,
        artifact_store: Optional[ArtifactStorePort] = None,
    ) -> None:
        """Store report options and optional artifact access for screenshots."""
        self._sample_size = max(int(affected_url_sample_size), 1)
        self._artifact_store = artifact_store

    def _compose(self, run: AnalysisRun):
        """Build the audit document and attach adapter-level typography metadata."""
        document = compose_audit_report(
            run,
            affected_url_sample_size=self._sample_size,
            resolve_screenshot=self._resolve_screenshot,
        )
        font_css, typography_note = audit_font_css()
        document.font_face_css = font_css
        document.typography_note = typography_note
        return document

    def render_markdown(self, run: AnalysisRun) -> str:
        """Render the report in Markdown."""
        return render_audit_markdown(self._compose(run))

    def render_html(self, run: AnalysisRun) -> str:
        """Render the report in HTML with escaped untrusted content."""
        return render_audit_html(self._compose(run))

    def render_pdf(self, run: AnalysisRun) -> bytes:
        """Render the report as PDF derived from the HTML layout."""
        return html_to_pdf(self.render_html(run))

    def _resolve_screenshot(self, storage_ref: str) -> Optional[bytes]:
        """Load screenshot bytes when the artifact store can resolve the ref."""
        if self._artifact_store is None:
            return None
        try:
            return self._artifact_store.read_reference(storage_ref)
        except (ValidationError, OSError, ValueError):
            return None