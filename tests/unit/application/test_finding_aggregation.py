"""Unit tests for finding aggregation and ranking."""

from datetime import datetime, timezone

from application.agents.contracts import AgentFailure, AgentResult
from application.agents.finding_factory import make_finding
from application.orchestration.finding_aggregation import FindingAggregationService
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import (
    AgentKind,
    AgentTaskStatus,
    EvidenceKind,
    FailureClassification,
    Severity,
)


def _result(*findings: Finding, failed: bool = False) -> AgentResult:
    """Build a minimal agent result fixture."""
    return AgentResult(
        task_id="task",
        run_id="run",
        agent_name=AgentKind.SEO,
        page_url="https://example.com/",
        status=AgentTaskStatus.FAILED if failed else AgentTaskStatus.SUCCEEDED,
        findings=findings,
        failure=(
            AgentFailure(
                classification=FailureClassification.PERMANENT,
                code="AGENT_EXCEPTION",
                message="failed",
                retryable=False,
            )
            if failed
            else None
        ),
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
    )


def test_aggregation_dedupes_and_ranks_by_severity() -> None:
    """Critical findings should rank above info and duplicates should merge."""
    critical = make_finding(
        category="security",
        severity=Severity.CRITICAL,
        title="Secret",
        description="secret",
        page_url="https://example.com/",
        summary="masked",
        kind=EvidenceKind.DOM,
        signal="secret",
    )
    info = make_finding(
        category="seo",
        severity=Severity.INFO,
        title="Info",
        description="info",
        page_url="https://example.com/",
        summary="info",
        kind=EvidenceKind.DOM,
        signal="info",
    )
    duplicate = Finding(
        finding_id="other",
        category=critical.category,
        severity=critical.severity,
        title=critical.title,
        description=critical.description,
        fingerprint=critical.fingerprint,
        evidence=list(critical.evidence),
    )

    aggregated = FindingAggregationService().aggregate(
        (_result(info), _result(critical, duplicate), _result(failed=True)),
    )

    assert [item.severity for item in aggregated.findings] == [
        Severity.CRITICAL,
        Severity.INFO,
    ]
    assert aggregated.agent_failures
    assert len(aggregated.findings) == 2


def test_aggregation_keeps_distinct_evidence_on_same_page() -> None:
    """A second target on the same source page must not be dropped."""
    first = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/",
        summary="source=https://example.com/ target=https://example.com/a status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/a",
    )
    second = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/",
        summary="source=https://example.com/ target=https://example.com/b status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/a",
    )
    aggregated = FindingAggregationService().aggregate((_result(first, second),))
    assert len(aggregated.findings) == 1
    assert len(aggregated.findings[0].evidence) == 2


def test_aggregation_keeps_distinct_target_fingerprints() -> None:
    """Different normalized targets must not collapse into one finding."""
    first = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/",
        summary="source=https://example.com/ target=https://example.com/a status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/a",
    )
    second = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/",
        summary="source=https://example.com/ target=https://example.com/b status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/b",
    )
    aggregated = FindingAggregationService().aggregate((_result(first), _result(second)))
    assert len(aggregated.findings) == 2


def test_aggregation_merges_affected_urls_for_same_fingerprint() -> None:
    """Equivalent findings across pages keep one record and all URLs."""
    first = make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing document title",
        description="missing title",
        page_url="https://example.com/",
        summary="page-1",
        kind=EvidenceKind.DOM,
        signal="missing_title",
    )
    second = make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing document title",
        description="missing title",
        page_url="https://example.com/about",
        summary="page-2",
        kind=EvidenceKind.DOM,
        signal="missing_title",
    )

    aggregated = FindingAggregationService().aggregate((_result(first), _result(second)))

    assert len(aggregated.findings) == 1
    assert [item.page_url for item in aggregated.findings[0].evidence] == [
        "https://example.com/",
        "https://example.com/about",
    ]
    assert aggregated.affected_urls[first.fingerprint] == (
        "https://example.com/",
        "https://example.com/about",
    )

