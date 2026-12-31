"""Tests for audit executive summary wording."""

from application.reporting.audit_executive_summary import build_executive_summary
from application.agents.finding_factory import make_finding
from domain.value_objects.enums import EvidenceKind, Severity


def test_names_critical_and_high_titles() -> None:
    """Executive summary lists critical and high finding titles."""
    critical = make_finding(
        category="security",
        severity=Severity.CRITICAL,
        title="Secret exposed in page",
        description="d",
        page_url="https://example.com/",
        summary="s",
        kind=EvidenceKind.DOM,
        signal="secret",
    )
    high = make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing title",
        description="d",
        page_url="https://example.com/",
        summary="s",
        kind=EvidenceKind.DOM,
        signal="title",
    )
    text = build_executive_summary([critical, high], [])
    assert "Critical: Secret exposed in page" in text
    assert "High: Missing title" in text