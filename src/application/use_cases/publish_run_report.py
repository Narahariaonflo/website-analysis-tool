"""Use case for report publication."""

from __future__ import annotations

from datetime import timedelta
from hashlib import sha256
from typing import Tuple
from uuid import uuid4

from application.reporting.scan_coverage import build_scan_coverage
from application.reporting.terminal_outcome import apply_terminal_outcome
from domain.entities.analysis_run import ReportArtifact
from domain.exceptions.errors import ValidationError
from domain.services.reporting import summarize_findings
from domain.value_objects.enums import ReportFormat, RunState
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.report_renderer import ReportRendererPort
from ports.outbound.repository import ScanRepositoryPort


class PublishRunReport:
    """Render and persist a report for a run."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        artifact_store: ArtifactStorePort,
        report_renderer: ReportRendererPort,
        logger: StructuredLoggerPort,
        report_retention_days: int,
        page_analysis_batch_size: int,
    ) -> None:
        """Store dependencies for report publication."""
        self._repository = repository
        self._artifact_store = artifact_store
        self._report_renderer = report_renderer
        self._logger = logger
        self._report_retention_days = report_retention_days
        self._page_analysis_batch_size = page_analysis_batch_size

    def execute(self, tenant_id: str, run_id: str) -> Tuple[str, str]:
        """Create Markdown and HTML report artifacts for an aggregated run."""
        run = self._repository.get_run(tenant_id, run_id)
        if run is None:
            self._logger.error("analysis_run.not_found", {"scan_run_id": run_id})
            raise ValidationError("run_id not found")
        if run.state is not RunState.AGGREGATING:
            raise ValidationError("run must be in AGGREGATING state")

        apply_terminal_outcome(run)
        run.summary = {
            **run.summary,
            **summarize_findings(run.findings),
            "scan_coverage": build_scan_coverage(run, self._page_analysis_batch_size),
        }
        run.transition_to(RunState.RENDERING)
        markdown = self._report_renderer.render_markdown(run)
        html = self._report_renderer.render_html(run)
        pdf = self._report_renderer.render_pdf(run)
        markdown_name = f"{run.tenant_id}/{run.run_id}/{uuid4()}.md"
        html_name = f"{run.tenant_id}/{run.run_id}/{uuid4()}.html"
        pdf_name = f"{run.tenant_id}/{run.run_id}/{uuid4()}.pdf"
        markdown_ref = self._artifact_store.save_text(markdown_name, markdown)
        html_ref = self._artifact_store.save_text(html_name, html)
        pdf_ref = self._artifact_store.save_bytes(pdf_name, pdf)
        retained_until = run.created_at + timedelta(days=self._report_retention_days)
        run.add_artifact(
            ReportArtifact(
                artifact_id=str(uuid4()),
                run_id=run.run_id,
                format=ReportFormat.MARKDOWN,
                storage_ref=markdown_ref,
                checksum=sha256(markdown.encode("utf-8")).hexdigest(),
                retention_until=retained_until,
            ),
        )
        run.add_artifact(
            ReportArtifact(
                artifact_id=str(uuid4()),
                run_id=run.run_id,
                format=ReportFormat.HTML,
                storage_ref=html_ref,
                checksum=sha256(html.encode("utf-8")).hexdigest(),
                retention_until=retained_until,
            ),
        )
        run.add_artifact(
            ReportArtifact(
                artifact_id=str(uuid4()),
                run_id=run.run_id,
                format=ReportFormat.PDF,
                storage_ref=pdf_ref,
                checksum=sha256(pdf).hexdigest(),
                retention_until=retained_until,
            ),
        )
        run.finalize()
        expected = str(run.summary.get("report_state") or "")
        if run.state.value != expected:
            raise ValidationError("published report_state must match run state")
        run.summary = {**run.summary, "aggregation_phase": "complete"}
        self._repository.save_run(run)
        self._logger.info(
            "analysis_run.report_published",
            {
                "scan_run_id": run.run_id,
                "tenant_id": run.tenant_id,
                "state": run.state.value,
                "report_formats": ["html", "markdown", "pdf"],
            },
        )
        return markdown_ref, html_ref
