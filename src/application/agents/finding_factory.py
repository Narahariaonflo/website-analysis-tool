"""Helpers for evidence-backed agent findings."""

from __future__ import annotations

import re
from typing import Optional
from uuid import uuid4

from domain.entities.analysis_run import Evidence, Finding
from domain.value_objects.enums import (
    EvidenceKind,
    FindingClassification,
    Severity,
    VerificationStatus,
)

_HEURISTIC_PREFIX = "Heuristic judgement (not a reproduced defect). "
_RECOMMENDATION_PREFIX = " Recommendation: "
_IMPACT_PREFIX = "Impact: "
_FIX_PREFIX = " Fix: "


def make_heuristic_finding(
    *,
    category: str,
    severity: Severity,
    title: str,
    observation: str,
    recommendation: str,
    page_url: str,
    summary: str,
    signal: str,
    confidence: float = 0.75,
    location: str = "",
    evidence_kind: EvidenceKind = EvidenceKind.DOM,
    artifact_ref: Optional[str] = None,
    business_impact: str = "",
    technical_impact: str = "",
) -> Finding:
    """Create a heuristic observation backed by DOM or screenshot evidence."""
    description = (
        f"{_HEURISTIC_PREFIX}{observation.rstrip('.')}."
        f"{_RECOMMENDATION_PREFIX}{recommendation.rstrip('.')}."
    )
    method = (
        "deterministic_layout_metrics"
        if category == "layout"
        else "deterministic_dom_heuristic"
    )
    return make_finding(
        category=category,
        severity=severity,
        title=title,
        description=description,
        page_url=page_url,
        summary=summary,
        kind=evidence_kind,
        signal=signal,
        locator=f"heuristic:{category}",
        confidence=confidence,
        location=location or summary,
        artifact_ref=artifact_ref,
        classification=FindingClassification.HEURISTIC_JUDGEMENT,
        verification_status=VerificationStatus.UNVERIFIED,
        recommended_fix=recommendation,
        business_impact=business_impact,
        technical_impact=technical_impact or observation,
        detection_method=method,
        reproduction_steps=(
            f"Open {page_url} and review the captured evidence summary "
            "against the stated observation."
        ),
    )


def make_finding(
    *,
    category: str,
    severity: Severity,
    title: str,
    description: str,
    page_url: str,
    summary: str,
    kind: EvidenceKind,
    signal: str,
    rule_id: str = "",
    locator: str = "",
    artifact_ref: Optional[str] = None,
    confidence: float = 1.0,
    location: str = "",
    classification: Optional[FindingClassification] = None,
    verification_status: Optional[VerificationStatus] = None,
    screenshot_ref: Optional[str] = None,
    reproduction_steps: str = "",
    business_impact: str = "",
    technical_impact: str = "",
    recommended_fix: str = "",
    detection_method: str = "",
) -> Finding:
    """Create one finding with required evidence and deterministic fingerprint."""
    evidence = Evidence(
        evidence_id=str(uuid4()),
        kind=kind,
        page_url=page_url,
        summary=summary,
        artifact_ref=artifact_ref,
    )
    fingerprint = "|".join(
        part for part in (category, locator, signal, rule_id) if part
    )
    impact, fix = _parse_legacy_impact_fix(description)
    resolved_classification = classification or _infer_classification(
        kind=kind,
        rule_id=rule_id,
        locator=locator,
        summary=summary,
    )
    resolved_verification = verification_status or _infer_verification(
        resolved_classification,
    )
    shot = screenshot_ref or artifact_ref
    return Finding(
        finding_id=str(uuid4()),
        category=category,
        severity=severity,
        title=title,
        description=description,
        fingerprint=fingerprint,
        evidence=[evidence],
        confidence=confidence,
        location=location or summary,
        classification=resolved_classification,
        screenshot_ref=shot,
        reproduction_steps=reproduction_steps or _default_reproduction(
            page_url,
            kind,
            summary,
        ),
        business_impact=business_impact or impact,
        technical_impact=technical_impact or summary,
        recommended_fix=recommended_fix or fix,
        detection_method=detection_method or _infer_detection_method(
            kind,
            rule_id,
            locator,
        ),
        verification_status=resolved_verification,
    )


def _parse_legacy_impact_fix(description: str) -> tuple[str, str]:
    """Support SEO-style Impact:/Fix: sentences without duplicating description."""
    impact = ""
    fix = ""
    if _IMPACT_PREFIX in description:
        after = description.split(_IMPACT_PREFIX, 1)[1]
        impact = after.split(_FIX_PREFIX, 1)[0].strip().rstrip(".")
    if _FIX_PREFIX in description:
        fix = description.split(_FIX_PREFIX, 1)[1].strip().rstrip(".")
    return impact, fix


def _infer_classification(
    *,
    kind: EvidenceKind,
    rule_id: str,
    locator: str,
    summary: str,
) -> FindingClassification:
    if locator.startswith("heuristic:"):
        return FindingClassification.HEURISTIC_JUDGEMENT
    if rule_id:
        return FindingClassification.RULE_BASED
    if kind is EvidenceKind.RESPONSE and "status=" in summary:
        return FindingClassification.REPRODUCED_DEFECT
    if kind in (EvidenceKind.DOM, EvidenceKind.METRIC, EvidenceKind.TOOL_OUTPUT):
        return FindingClassification.DIRECT_OBSERVATION
    if kind is EvidenceKind.CONSOLE:
        return FindingClassification.DIRECT_OBSERVATION
    return FindingClassification.DIRECT_OBSERVATION


def _infer_verification(
    classification: FindingClassification,
) -> VerificationStatus:
    if classification is FindingClassification.HEURISTIC_JUDGEMENT:
        return VerificationStatus.UNVERIFIED
    if classification is FindingClassification.AI_RECOMMENDATION:
        return VerificationStatus.UNVERIFIED
    if classification is FindingClassification.UNVERIFIED_OBSERVATION:
        return VerificationStatus.UNVERIFIED
    return VerificationStatus.VERIFIED


def _infer_detection_method(
    kind: EvidenceKind,
    rule_id: str,
    locator: str,
) -> str:
    if locator.startswith("heuristic:"):
        return "deterministic_heuristic"
    if rule_id:
        return f"axe_rule:{rule_id}"
    if kind is EvidenceKind.RESPONSE:
        return "http_link_probe"
    if kind is EvidenceKind.METRIC:
        return "performance_metric"
    if kind is EvidenceKind.CONSOLE:
        return "browser_console"
    if kind is EvidenceKind.SCREENSHOT:
        return "screenshot_capture"
    if kind is EvidenceKind.TOOL_OUTPUT:
        return "tool_output"
    return "dom_snapshot"


def _default_reproduction(page_url: str, kind: EvidenceKind, summary: str) -> str:
    if kind is EvidenceKind.RESPONSE and "target=" in summary:
        target = _token_value(summary, "target")
        if target:
            return (
                f"On {page_url}, follow or request the link to {target} "
                "and compare the response to the evidence status."
            )
    return f"Open {page_url} and reproduce using the evidence summary provided."


def _token_value(summary: str, key: str) -> str:
    pattern = re.compile(rf"\b{re.escape(key)}=(\S+)")
    match = pattern.search(summary)
    return match.group(1) if match else ""