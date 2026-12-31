"""Tests for professional audit HTML/Markdown/PDF rendering."""

from __future__ import annotations

from adapters.outbound.filesystem.report_renderer import SimpleReportRenderer
from application.agents.finding_factory import make_finding, make_heuristic_finding
from application.reporting.scan_coverage import build_scan_coverage
from application.use_cases.publish_run_report import PublishRunReport
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.value_objects.enums import EvidenceKind, RunState, Severity
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.support.recording_logger import RecordingLogger
from tests.unit.application.test_publish_run_report import FakeRepo, MemoryStore

_REQUIRED_SECTIONS = (
    b"Executive summary",
    b"Overall verdict",
    b"Website overview",
    b"Pages inspected",
    b"Category assessments",
    b"Methodology",
    b"Limitations",
)


def _run_with_finding(**kwargs) -> AnalysisRun:
    finding = make_finding(
        category=kwargs.get("category", "seo"),
        severity=Severity.MEDIUM,
        title=kwargs.get("title", "Missing meta description"),
        description="Page lacks meta description.",
        page_url="https://example.com/",
        summary="no meta description",
        kind=EvidenceKind.DOM,
        signal="missing_meta",
    )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        state=RunState.AGGREGATING,
    )
    run.pages = [PageTarget("https://example.com/", 0)]
    run.findings = [finding]
    run.coverage = CoverageStats(
        pages_discovered=1,
        pages_eligible=1,
        pages_planned=1,
        pages_scanned=1,
    )
    run.summary = {
        "report_state": "COMPLETED",
        "affected_urls_by_fingerprint": {finding.fingerprint: ["https://example.com/"]},
        "limitations": [],
    }
    return run


def test_html_contains_required_audit_sections() -> None:
    """Fixture-shaped runs render the professional report skeleton."""
    run = _run_with_finding()
    run.summary["scan_coverage"] = build_scan_coverage(run, 20)
    html = SimpleReportRenderer(5).render_html(run).encode("utf-8")
    for marker in _REQUIRED_SECTIONS:
        assert marker in html
    assert b"SEO &amp; discoverability" in html or b"SEO & discoverability" in html
    assert b"Observation:" in html


def test_missing_screenshot_does_not_crash_rendering() -> None:
    """Broken screenshot refs are skipped without failing the report."""
    heuristic = make_heuristic_finding(
        category="layout",
        severity=Severity.LOW,
        title="Horizontal viewport overflow detected",
        observation="Content exceeds viewport width.",
        recommendation="Review responsive CSS.",
        page_url="https://example.com/",
        summary="overflow",
        signal="overflow",
        artifact_ref="missing-shot.png",
    )
    run = _run_with_finding()
    run.findings = [heuristic]
    run.summary["affected_urls_by_fingerprint"] = {
        heuristic.fingerprint: ["https://example.com/"],
    }

    class BrokenStore:
        def read_reference(self, storage_ref: str) -> bytes:
            raise ValueError("missing")

    renderer = SimpleReportRenderer(5, artifact_store=BrokenStore())  # type: ignore[arg-type]
    html = renderer.render_html(run)
    assert "Horizontal viewport overflow" in html
    assert renderer.render_pdf(run).startswith(b"%PDF")


def test_publish_run_stores_pdf_artifact() -> None:
    """Publication persists HTML, Markdown, and PDF artifacts."""
    run = _run_with_finding()
    run.summary["scan_coverage"] = build_scan_coverage(run, 20)
    repo = FakeRepo(run)
    store = MemoryStore()
    PublishRunReport(
        repository=repo,
        artifact_store=store,
        report_renderer=SimpleReportRenderer(5),
        logger=RecordingLogger(),
        report_retention_days=7,
        page_analysis_batch_size=20,
    ).execute("tenant-a", run.run_id)
    assert any(key.endswith(".pdf") for key in store.objects)
    assert len([a for a in repo.run.artifacts]) == 3