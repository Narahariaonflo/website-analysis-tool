"""Evidence-oriented finding fields, classification, and merge behaviour."""

from application.agents.finding_factory import make_finding, make_heuristic_finding
from application.orchestration.finding_aggregation import FindingAggregationService
from domain.services.finding_merge import merge_locations
from domain.value_objects.enums import (
    EvidenceKind,
    FindingClassification,
    Severity,
    VerificationStatus,
)
from tests.unit.application.test_finding_aggregation import _result


def test_merge_locations_preserves_distinct_hints() -> None:
    """Merged findings must keep every unique element hint."""
    assert merge_locations("title", "h1") == "title | h1"
    assert merge_locations("title | h1", "title") == "title | h1"


def test_aggregation_merge_preserves_location_across_pages() -> None:
    """Same fingerprint on different selectors must not drop location metadata."""
    first = make_finding(
        category="accessibility",
        severity=Severity.MEDIUM,
        title="Accessibility violation: color-contrast",
        description="Low contrast",
        page_url="https://example.com/",
        summary="rule=color-contrast impact=serious selector=#hero",
        kind=EvidenceKind.TOOL_OUTPUT,
        signal="color-contrast",
        rule_id="color-contrast",
        location="#hero",
    )
    second = make_finding(
        category="accessibility",
        severity=Severity.MEDIUM,
        title="Accessibility violation: color-contrast",
        description="Low contrast",
        page_url="https://example.com/about",
        summary="rule=color-contrast impact=serious selector=.card",
        kind=EvidenceKind.TOOL_OUTPUT,
        signal="color-contrast",
        rule_id="color-contrast",
        location=".card",
    )
    aggregated = FindingAggregationService().aggregate((_result(first), _result(second)))
    assert len(aggregated.findings) == 1
    assert aggregated.findings[0].location == "#hero | .card"
    assert aggregated.findings[0].classification is FindingClassification.RULE_BASED
    assert aggregated.findings[0].verification_status is VerificationStatus.VERIFIED


def test_factory_classifies_heuristic_and_reproduced_defect() -> None:
    """Heuristic and link probes must map to the approved classifications."""
    heuristic = make_heuristic_finding(
        category="layout",
        severity=Severity.MEDIUM,
        title="Overflow",
        observation="Wide content",
        recommendation="Add max-width",
        page_url="https://example.com/",
        summary="overflow=12px",
        signal="horizontal_viewport_overflow",
        artifact_ref="shots/mobile.png",
    )
    assert heuristic.classification is FindingClassification.HEURISTIC_JUDGEMENT
    assert heuristic.verification_status is VerificationStatus.UNVERIFIED
    assert heuristic.screenshot_ref == "shots/mobile.png"
    assert heuristic.recommended_fix == "Add max-width"

    broken = make_finding(
        category="broken_link",
        severity=Severity.HIGH,
        title="Broken link detected",
        description="gone",
        page_url="https://example.com/",
        summary="source=https://example.com/ target=https://example.com/missing status=404",
        kind=EvidenceKind.RESPONSE,
        signal="broken",
        locator="https://example.com/missing",
    )
    assert broken.classification is FindingClassification.REPRODUCED_DEFECT
    assert broken.verification_status is VerificationStatus.VERIFIED
    assert "missing" in broken.reproduction_steps


def test_aggregation_dedupes_issue_but_keeps_distinct_pages() -> None:
    """One underlying SEO gap across URLs merges evidence without losing pages."""
    first = make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing document title",
        description="Impact: Tabs look blank. Fix: Add title.",
        page_url="https://example.com/",
        summary="page-a",
        kind=EvidenceKind.DOM,
        signal="missing_title",
        location="title",
    )
    second = make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing document title",
        description="Impact: Tabs look blank. Fix: Add title.",
        page_url="https://example.com/about",
        summary="page-b",
        kind=EvidenceKind.DOM,
        signal="missing_title",
        location="title",
    )
    aggregated = FindingAggregationService().aggregate((_result(first), _result(second)))
    assert len(aggregated.findings) == 1
    pages = [row.page_url for row in aggregated.findings[0].evidence]
    assert pages == ["https://example.com/", "https://example.com/about"]
    assert aggregated.findings[0].business_impact == "Tabs look blank"
    assert aggregated.findings[0].recommended_fix == "Add title"