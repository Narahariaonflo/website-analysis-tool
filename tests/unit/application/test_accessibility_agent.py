"""Unit tests for accessibility findings mapped from captured axe audits."""

from __future__ import annotations

from application.accessibility_limitations import (
    AUTOMATED_CHECKS_ONLY,
    FRAMES_NOT_SCANNED,
)
from application.agent_services.accessibility_agent import AccessibilityAgentService
from application.agents.contracts import AgentTask, PageEvidenceRef
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import AgentKind, AgentTaskStatus, Severity
from domain.value_objects.scan import ScanPreferences
from ports.outbound.results import AccessibilityAuditResult, AccessibilityViolation


def _task(audit: AccessibilityAuditResult | None) -> AgentTask:
    return AgentTask(
        run_id="run-1",
        tenant_id="tenant-a",
        agent_name=AgentKind.ACCESSIBILITY,
        page_target=PageTarget(url="https://example.com/page", depth=0),
        scan_preferences=ScanPreferences(max_pages=1, max_depth=0),
        page_evidence=PageEvidenceRef(
            page_url="https://example.com/page",
            dom_summary="<html></html>",
            accessibility=audit,
        ),
    )


def test_scan_failure_is_permanent_with_limitation_warning() -> None:
    """Missing or failed scans must not be reported as SKIPPED."""
    result = AccessibilityAgentService().execute(
        _task(
            AccessibilityAuditResult(
                page_url="https://example.com/page",
                failure_code="ACCESSIBILITY_SCAN_FAILED",
            ),
        ),
    )
    assert result.status == AgentTaskStatus.FAILED
    assert result.failure is not None
    assert result.failure.retryable is False
    assert result.warnings == ("ACCESSIBILITY_SCAN_FAILED:https://example.com/page",)


def test_violations_become_findings_with_disclaimer() -> None:
    """Each node becomes a finding with severity, location, and WCAG context."""
    audit = AccessibilityAuditResult(
        page_url="https://example.com/page",
        violations=(
            AccessibilityViolation(
                rule_id="color-contrast",
                impact="serious",
                target="p.lede",
                summary="Elements must have sufficient color contrast",
                standards=("wcag2aa", "wcag143"),
                html='<p class="lede">Hi</p>',
                detail="contrast 2.1:1",
            ),
        ),
        artifact_ref="/tmp/accessibility.json",
    )
    result = AccessibilityAgentService().execute(_task(audit))
    assert result.status == AgentTaskStatus.SUCCEEDED
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.severity == Severity.HIGH
    assert finding.location == "p.lede"
    assert "1.4.3" in finding.description
    assert "not a manual WCAG assessment" in finding.description
    assert "rule=color-contrast" in finding.evidence[0].summary
    assert AUTOMATED_CHECKS_ONLY in result.warnings


def test_frame_tested_uses_dedicated_limitation_code() -> None:
    """iframe gaps are called out without a generic needs-review prefix."""
    audit = AccessibilityAuditResult(
        page_url="https://example.com/page",
        needs_review=("frame-tested", "color-contrast-enhanced"),
    )
    result = AccessibilityAgentService().execute(_task(audit))
    assert FRAMES_NOT_SCANNED in result.warnings
    assert "ACCESSIBILITY_NEEDS_MANUAL_REVIEW:color-contrast-enhanced" in result.warnings