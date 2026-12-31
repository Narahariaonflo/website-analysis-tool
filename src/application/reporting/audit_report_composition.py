"""Compose a deterministic audit report model from a terminal analysis run."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from application.reporting.audit_executive_summary import build_executive_summary
from application.reporting.audit_report_coverage import agent_task_coverage_sentence
from application.reporting.audit_report_sections import (
    AUDIT_SECTION_ORDER,
    SECTION_TITLES,
    performance_was_measured,
    section_for_category,
    section_for_finding,
)
from application.reporting.scan_coverage import terminal_report_state
from domain.entities.analysis_run import AnalysisRun, Finding
from domain.services.reporting import build_report_title
from domain.value_objects.enums import FindingClassification, Severity, VerificationStatus

_SEVERITY_RANK = {
    Severity.CRITICAL: 5,
    Severity.HIGH: 4,
    Severity.MEDIUM: 3,
    Severity.LOW: 2,
    Severity.INFO: 1,
}

_VERIFIED_CLASSIFICATIONS = frozenset(
    {
        FindingClassification.REPRODUCED_DEFECT,
        FindingClassification.DIRECT_OBSERVATION,
        FindingClassification.RULE_BASED,
    },
)


@dataclass(frozen=True)
class CategoryScore:
    """Severity-based category assessment (no numeric health score)."""

    section_id: str
    title: str
    measured: bool
    severity_counts: Dict[str, int]
    headline: str
    detail: str


@dataclass(frozen=True)
class RoadmapItem:
    """One prioritised remediation step derived from a recorded finding."""

    rank: int
    title: str
    severity: str
    action: str


@dataclass(frozen=True)
class FindingView:
    """One finding prepared for human report sections."""

    finding: Finding
    observation: str
    impact: str
    evidence_lines: Tuple[str, ...]
    is_heuristic: bool
    is_verified: bool
    affected_urls: Tuple[str, ...]
    screenshot_embed: Optional[str]


@dataclass
class AuditReportDocument:
    """Structured audit report content."""

    title: str
    run_id: str
    target_url: str
    terminal_state: str
    generated_at: str
    executive_summary: str
    overall_verdict: str
    website_overview: str
    pages_inspected: Tuple[str, ...]
    category_scores: Tuple[CategoryScore, ...]
    section_findings: Dict[str, Tuple[FindingView, ...]]
    other_findings: Tuple[FindingView, ...]
    roadmap: Tuple[RoadmapItem, ...]
    methodology: str
    methodology_agent_tasks: str
    typography_note: str
    font_face_css: str
    limitations: Tuple[str, ...]
    coverage: dict


def compose_audit_report(
    run: AnalysisRun,
    *,
    affected_url_sample_size: int,
    resolve_screenshot: Optional[Callable[[str], Optional[bytes]]] = None,
) -> AuditReportDocument:
    """Build a report document without LLM assistance."""
    coverage = dict(run.summary.get("scan_coverage") or {})
    limitations = _limitations(run)
    executive = build_executive_summary(run.findings, limitations)
    affected = run.summary.get("affected_urls_by_fingerprint") or {}
    sample = max(int(affected_url_sample_size), 1)

    by_section: Dict[str, List[FindingView]] = defaultdict(list)
    other: List[FindingView] = []
    for finding in run.findings:
        view = _finding_view(finding, affected, sample, resolve_screenshot)
        section = section_for_finding(finding)
        if section:
            by_section[section].append(view)
        else:
            other.append(view)

    category_scores = _category_scores(run.findings, coverage)
    section_findings = {
        key: tuple(by_section.get(key, ()))
        for key in AUDIT_SECTION_ORDER
        if by_section.get(key) or _section_was_measured(key, coverage, run.findings)
    }
    roadmap = _remediation_roadmap(run.findings)
    pages = tuple(page.url for page in run.pages)
    overview = _website_overview(run, coverage, pages)
    verdict = _overall_verdict(run, run.findings, limitations)
    methodology = _methodology_text()
    agent_tasks = agent_task_coverage_sentence(coverage) or ""

    return AuditReportDocument(
        title=build_report_title(run),
        run_id=run.run_id,
        target_url=run.target_url.value,
        terminal_state=terminal_report_state(run),
        generated_at=run.updated_at.isoformat(),
        executive_summary=executive,
        overall_verdict=verdict,
        website_overview=overview,
        pages_inspected=pages,
        category_scores=category_scores,
        section_findings=section_findings,
        other_findings=tuple(other),
        roadmap=roadmap,
        methodology=methodology,
        methodology_agent_tasks=agent_tasks,
        typography_note="",
        font_face_css="",
        limitations=tuple(limitations),
        coverage=coverage,
    )


def _limitations(run: AnalysisRun) -> List[str]:
    items = list(run.summary.get("limitations", []))
    if run.failure_reason and run.failure_reason not in items:
        items.append(run.failure_reason)
    return items


def _finding_view(
    finding: Finding,
    affected: dict,
    sample: int,
    resolve_screenshot: Optional[Callable[[str], Optional[bytes]]],
) -> FindingView:
    urls = tuple(_urls_for(finding, affected))
    observation = finding.description
    impact = finding.business_impact or finding.technical_impact or ""
    evidence_lines = tuple(
        f"{item.page_url}: {item.summary}" for item in finding.evidence[:sample]
    )
    is_heuristic = finding.classification is FindingClassification.HEURISTIC_JUDGEMENT
    is_verified = (
        finding.verification_status is VerificationStatus.VERIFIED
        or finding.classification in _VERIFIED_CLASSIFICATIONS
    )
    embed = None
    if finding.screenshot_ref and resolve_screenshot:
        payload = resolve_screenshot(finding.screenshot_ref)
        if payload and _is_image_bytes(payload):
            import base64

            mime = _image_mime(payload)
            embed = f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"
    return FindingView(
        finding=finding,
        observation=observation,
        impact=impact,
        evidence_lines=evidence_lines,
        is_heuristic=is_heuristic,
        is_verified=is_verified,
        affected_urls=urls[:sample],
        screenshot_embed=embed,
    )


def _urls_for(finding: Finding, affected: dict) -> Sequence[str]:
    urls = list(affected.get(finding.fingerprint) or [])
    if urls:
        return urls
    return list(dict.fromkeys(item.page_url for item in finding.evidence))


def _category_scores(findings: Sequence[Finding], coverage: dict) -> Tuple[CategoryScore, ...]:
    by_section: Dict[str, List[Finding]] = defaultdict(list)
    for finding in findings:
        section = section_for_finding(finding)
        if section:
            by_section[section].append(finding)

    scores: List[CategoryScore] = []
    perf_hint = performance_was_measured(coverage)
    for section_id in AUDIT_SECTION_ORDER:
        title = SECTION_TITLES[section_id]
        section_findings = by_section.get(section_id, [])
        measured = bool(section_findings) or (
            section_id == perf_hint.section_id and perf_hint.measured
        )
        counts = Counter(f.severity.value for f in section_findings)
        headline, detail = _score_headline(section_findings, measured, perf_hint, section_id)
        scores.append(
            CategoryScore(
                section_id=section_id,
                title=title,
                measured=measured,
                severity_counts=dict(counts),
                headline=headline,
                detail=detail,
            ),
        )
    return tuple(scores)


def _score_headline(
    section_findings: List[Finding],
    measured: bool,
    perf_hint,
    section_id: str,
) -> Tuple[str, str]:
    if not measured:
        return (
            "Not measured",
            "This category was not assessed or produced no recorded evidence in this run.",
        )
    if not section_findings:
        note = perf_hint.note if section_id == perf_hint.section_id else ""
        return (
            "Reviewed — no findings recorded",
            note or "Checks ran for this category; no issues were recorded in findings.",
        )
    top = max(section_findings, key=lambda item: _SEVERITY_RANK[item.severity])
    counts = Counter(item.severity.value for item in section_findings)
    parts = ", ".join(f"{counts[k]} {k}" for k in sorted(counts, key=lambda s: -_rank_name(s)))
    return (
        f"Findings present — highest severity: {top.severity.value}",
        f"{len(section_findings)} finding(s): {parts}.",
    )


def _rank_name(name: str) -> int:
    mapping = {item.value: _SEVERITY_RANK[item] for item in Severity}
    return mapping.get(name, 0)


def _section_was_measured(section_id: str, coverage: dict, findings: Sequence[Finding]) -> bool:
    if any(section_for_finding(f) == section_id for f in findings):
        return True
    if section_id == performance_was_measured(coverage).section_id:
        return performance_was_measured(coverage).measured
    return False


def _remediation_roadmap(findings: Sequence[Finding]) -> Tuple[RoadmapItem, ...]:
    """Prioritised fixes from recorded findings only."""
    ordered = sorted(
        findings,
        key=lambda item: (-_SEVERITY_RANK[item.severity], item.title),
    )
    items: List[RoadmapItem] = []
    for rank, finding in enumerate(ordered, start=1):
        if finding.recommended_fix and finding.recommended_fix.strip():
            action = finding.recommended_fix.strip()
        else:
            action = "No recommended fix was recorded for this finding."
        items.append(
            RoadmapItem(
                rank=rank,
                title=finding.title,
                severity=finding.severity.value,
                action=action,
            ),
        )
    return tuple(items)


def _website_overview(run: AnalysisRun, coverage: dict, pages: Sequence[str]) -> str:
    planned = coverage.get("pages_planned", run.coverage.pages_planned)
    captured = coverage.get("pages_captured", run.coverage.pages_scanned)
    failed = coverage.get("pages_failed", 0)
    return (
        f"Target {run.target_url.value} was inspected read-only. "
        f"{captured} of {planned} planned page(s) were captured"
        f"{f' with {failed} capture failure(s)' if failed else ''}. "
        f"{len(run.findings)} evidence-backed finding(s) were recorded across "
        f"{len(pages)} queued page target(s)."
    )


def _overall_verdict(
    run: AnalysisRun,
    findings: Sequence[Finding],
    limitations: Sequence[str],
) -> str:
    state = terminal_report_state(run)
    if not findings:
        base = "No material issues were recorded in findings for this run."
    else:
        critical = sum(1 for item in findings if item.severity is Severity.CRITICAL)
        high = sum(1 for item in findings if item.severity is Severity.HIGH)
        if critical:
            base = f"Immediate attention recommended: {critical} critical finding(s) recorded."
        elif high:
            base = f"Notable risks recorded: {high} high-severity finding(s) need remediation."
        else:
            base = "Issues were recorded at medium or lower severity; prioritize by business impact."
    partial = " Coverage was incomplete (partial run)." if state == "PARTIAL" else ""
    lim = f" See limitations ({len(limitations)})." if limitations else ""
    return base + partial + lim


def _is_image_bytes(payload: bytes) -> bool:
    """Accept common screenshot formats only."""
    return payload.startswith(b"\x89PNG\r\n\x1a\n") or payload.startswith(b"\xff\xd8\xff")


def _image_mime(payload: bytes) -> str:
    """Return a MIME type for supported screenshot bytes."""
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return "image/png"


def _methodology_text() -> str:
    return (
        "Automated read-only inspection: page capture, deterministic agent checks, "
        "and evidence aggregation. Category assessments summarize recorded findings "
        "and coverage only — no composite health score. Heuristic observations are "
        "labelled separately from verified or rule-based checks."
    )