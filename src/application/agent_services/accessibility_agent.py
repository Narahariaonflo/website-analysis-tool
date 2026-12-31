"""Turn the axe-core audit captured with a page into findings."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List, Sequence, Tuple

from application.accessibility_limitations import (
    AUTOMATED_CHECKS_ONLY,
    BELOW_MINIMUM_IMPACT_OMITTED,
    FINDINGS_TRUNCATED_PREFIX,
    FRAMES_NOT_SCANNED,
    NEEDS_MANUAL_REVIEW_PREFIX,
    PAGE_NOT_FULLY_LOADED,
)
from application.agents.contracts import AgentFailure, AgentResult, AgentTask
from application.agents.finding_factory import make_finding
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import (
    AgentTaskStatus,
    EvidenceKind,
    FailureClassification,
    Severity,
)
from ports.outbound.results import AccessibilityAuditResult, AccessibilityViolation


_IMPACT_SEVERITY = {
    "critical": Severity.CRITICAL,
    "serious": Severity.HIGH,
    "moderate": Severity.MEDIUM,
    "minor": Severity.LOW,
}
_IMPACT_ORDER = ("minor", "moderate", "serious", "critical")
_UNAVAILABLE = "ACCESSIBILITY_SCAN_UNAVAILABLE"
_FRAME_RULE = "frame-tested"
_CRITERION_TAG = re.compile(r"wcag(\d)(\d)(\d+)")
DISCLAIMER = "Automated axe-core check; this is not a manual WCAG assessment."


class AccessibilityAgentService:
    """Report axe violations at or above the configured impact."""

    def __init__(self, minimum_impact: str = "minor") -> None:
        """Store the impact floor; an unknown value keeps everything."""
        floor = (
            _IMPACT_ORDER.index(minimum_impact)
            if minimum_impact in _IMPACT_ORDER
            else 0
        )
        self._omitted = frozenset(_IMPACT_ORDER[:floor])

    def execute(self, task: AgentTask) -> AgentResult:
        """Return findings, or a failure when the page was not scanned."""
        started = datetime.now(timezone.utc)
        url = task.page_target.url
        audit = task.page_evidence.accessibility if task.page_evidence else None
        if audit is None or audit.failure_code:
            code = (audit.failure_code if audit else None) or _UNAVAILABLE
            return AgentResult(
                task_id=task.task_id,
                run_id=task.run_id,
                agent_name=task.agent_name,
                page_url=url,
                status=AgentTaskStatus.FAILED,
                failure=AgentFailure(
                    classification=FailureClassification.PERMANENT,
                    code=code,
                    message="accessibility scan did not run",
                    retryable=False,
                ),
                warnings=(f"{code}:{url}",),
                started_at=started,
                finished_at=datetime.now(timezone.utc),
            )
        reported = [
            item for item in audit.violations if item.impact not in self._omitted
        ]
        return AgentResult(
            task_id=task.task_id,
            run_id=task.run_id,
            agent_name=task.agent_name,
            page_url=url,
            status=AgentTaskStatus.SUCCEEDED,
            findings=tuple(_finding(url, audit, item) for item in reported),
            artifacts=((audit.artifact_ref,) if audit.artifact_ref else ()),
            warnings=_warnings(audit, len(audit.violations) - len(reported)),
            started_at=started,
            finished_at=datetime.now(timezone.utc),
        )


def _finding(
    page_url: str,
    audit: AccessibilityAuditResult,
    violation: AccessibilityViolation,
) -> Finding:
    """One element's violation; aggregation merges rows that share a rule."""
    summary = (
        f"rule={violation.rule_id} impact={violation.impact or 'unknown'} "
        f"selector={_one_line(violation.target)} "
        f"snippet={_one_line(violation.html)} detail={_one_line(violation.detail)}"
    )
    return make_finding(
        category="accessibility",
        severity=_IMPACT_SEVERITY.get(violation.impact, Severity.MEDIUM),
        title=f"Accessibility violation: {violation.rule_id}",
        description=(
            f"{violation.summary.rstrip('.')}. "
            f"{_standard(violation.standards)}. {DISCLAIMER}"
        ),
        page_url=page_url,
        summary=summary,
        kind=EvidenceKind.TOOL_OUTPUT,
        signal=violation.rule_id,
        rule_id=violation.rule_id,
        artifact_ref=audit.artifact_ref,
        location=violation.target,
    )


def _standard(tags: Sequence[str]) -> str:
    """Name the WCAG criteria axe tags the rule with, or say there are none."""
    criteria = [
        ".".join(match.groups())
        for match in map(_CRITERION_TAG.fullmatch, tags)
        if match
    ]
    if criteria:
        return f"Related WCAG success criteria: {', '.join(criteria)}"
    return "axe best-practice rule, not a WCAG success criterion"


def _warnings(audit: AccessibilityAuditResult, omitted: int) -> Tuple[str, ...]:
    """Say what the scan did not settle, so silence is not read as a pass."""
    warnings: List[str] = [AUTOMATED_CHECKS_ONLY]
    for rule_id in audit.needs_review:
        warnings.append(
            FRAMES_NOT_SCANNED
            if rule_id == _FRAME_RULE
            else f"{NEEDS_MANUAL_REVIEW_PREFIX}{rule_id}",
        )
    warnings.extend(
        f"{FINDINGS_TRUNCATED_PREFIX}{rule_id}" for rule_id in audit.truncated_rules
    )
    if not audit.page_loaded:
        warnings.append(PAGE_NOT_FULLY_LOADED)
    if omitted:
        warnings.append(BELOW_MINIMUM_IMPACT_OMITTED)
    return tuple(warnings)


def _one_line(value: str) -> str:
    return " ".join(value.split())
