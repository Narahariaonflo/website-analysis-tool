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
    b"Prioritised remediation roadmap",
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


def test_executive_summary_names_high_findings() -> None:
    """Critical and high findings appear by title in the executive summary."""
    run = _run_with_finding()
    run.findings[0] = make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing meta description",
        description="Page lacks meta description.",
        page_url="https://example.com/",
        summary="empty",
        kind=EvidenceKind.DOM,
        signal="missing_meta",
    )
    run.summary["scan_coverage"] = build_scan_coverage(run, 20)
    html = SimpleReportRenderer(5).render_html(run)
    assert "High: Missing meta description" in html


def test_roadmap_lists_fix_or_missing_message() -> None:
    """Roadmap uses recorded fixes or states when none were recorded."""
    with_fix = make_finding(
        category="seo",
        severity=Severity.LOW,
        title="With fix",
        description="d",
        page_url="https://example.com/",
        summary="s",
        kind=EvidenceKind.DOM,
        signal="a",
        recommended_fix="Add fix.",
    )
    without_fix = make_finding(
        category="seo",
        severity=Severity.MEDIUM,
        title="Without fix",
        description="d",
        page_url="https://example.com/",
        summary="s",
        kind=EvidenceKind.DOM,
        signal="b",
    )
    run = _run_with_finding()
    run.findings = [with_fix, without_fix]
    run.summary["affected_urls_by_fingerprint"] = {
        with_fix.fingerprint: ["https://example.com/"],
        without_fix.fingerprint: ["https://example.com/"],
    }
    run.summary["scan_coverage"] = build_scan_coverage(run, 20)
    html = SimpleReportRenderer(5).render_html(run)
    assert "No recommended fix was recorded" in html
    assert "Add fix." in html


def test_privacy_trust_finding_appears_in_security_section() -> None:
    """Privacy-related trust findings render under Security &amp; privacy."""
    privacy = make_heuristic_finding(
        category="trust",
        severity=Severity.MEDIUM,
        title="No privacy or policy links observed",
        observation="No privacy links.",
        recommendation="Add footer links.",
        page_url="https://example.com/",
        summary="privacy",
        signal="privacy",
    )
    run = _run_with_finding()
    run.findings = [privacy]
    run.summary["affected_urls_by_fingerprint"] = {
        privacy.fingerprint: ["https://example.com/"],
    }
    run.summary["scan_coverage"] = build_scan_coverage(run, 20)
    html = SimpleReportRenderer(5).render_html(run)
    assert "Security &amp; privacy" in html
    assert "No privacy or policy links observed" in html


def test_methodology_omits_zero_agent_task_fraction() -> None:
    """When agent task counts are zero, methodology avoids a 0 / 0 line."""
    run = _run_with_finding()
    run.summary["scan_coverage"] = {
        "pages_planned": 1,
        "pages_captured": 1,
        "agent_tasks_planned": 0,
        "agent_tasks_completed": 0,
    }
    html = SimpleReportRenderer(5).render_html(run)
    assert "0 / 0" not in html
    assert "Agent task counts were not recorded" in html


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