"""JSON preview retains every evidence row."""

from application.agents.finding_factory import make_finding
from application.orchestration.finding_aggregation import FindingAggregationService
from application.reporting.json_preview import build_report_preview
from domain.entities.analysis_run import AnalysisRun
from domain.value_objects.enums import EvidenceKind, RunState, Severity
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.unit.application.test_finding_aggregation import _result


def test_preview_includes_every_evidence_row() -> None:
    """Structured preview must not collapse to evidence[0] only."""
    first = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/a",
        summary="source=https://example.com/a target=https://example.com/missing status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/missing",
    )
    second = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/b",
        summary="source=https://example.com/b target=https://example.com/missing status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/missing",
    )
    aggregated = FindingAggregationService().aggregate((_result(first), _result(second)))
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(2, 0),
        state=RunState.COMPLETED,
    )
    run.findings = list(aggregated.findings)
    run.summary = {
        "affected_urls_by_fingerprint": {
            key: list(urls) for key, urls in aggregated.affected_urls.items()
        },
        "scan_coverage": {"pages_planned": 2, "pages_captured": 2, "pages_failed": 0},
    }
    preview = build_report_preview(run, sample_size=1)
    item = preview["findings_by_agent"]["broken_link"][0]
    assert len(item["evidence"]) == 2
    assert item["affected_url_count"] == 2
    assert len(item["affected_url_samples"]) == 1
    assert item["evidence"][1]["page_url"] == "https://example.com/b"
    assert item["evidence"][0]["target_url"] == "https://example.com/missing"
    assert item["evidence"][0]["status_code"] == 404
    assert item["evidence"][0]["classification"] is None


def test_preview_keeps_one_hundred_evidence_rows() -> None:
    """Structured preview must retain a large evidence set, not a sample."""
    findings = []
    for index in range(100):
        findings.append(
            make_finding(
                category="broken_link",
                severity=Severity.MEDIUM,
                title="Linked URL blocked",
                description="blocked",
                page_url=f"https://example.com/p{index}",
                summary=(
                    f"source=https://example.com/p{index} "
                    "target=https://cdn.example/blocked status=403 class=blocked"
                ),
                kind=EvidenceKind.RESPONSE,
                signal="blocked",
                locator="https://cdn.example/blocked",
            ),
        )
    aggregated = FindingAggregationService().aggregate(
        tuple(_result(item) for item in findings),
    )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(100, 0),
        state=RunState.COMPLETED,
    )
    run.findings = list(aggregated.findings)
    run.summary = {
        "affected_urls_by_fingerprint": {
            key: list(urls) for key, urls in aggregated.affected_urls.items()
        },
    }
    preview = build_report_preview(run, sample_size=5)
    item = preview["findings_by_agent"]["broken_link"][0]
    assert item["affected_url_count"] == 100
    assert len(item["affected_url_samples"]) == 5
    assert len(item["evidence"]) == 100
    assert item["evidence"][99]["classification"] == "blocked"
    assert item["evidence"][99]["status_code"] == 403
