"""Helpers for evidence-backed agent findings."""

from __future__ import annotations

from typing import Optional
from uuid import uuid4

from domain.entities.analysis_run import Evidence, Finding
from domain.value_objects.enums import EvidenceKind, Severity


_HEURISTIC_PREFIX = "Heuristic judgement (not a reproduced defect). "
_RECOMMENDATION_PREFIX = " Recommendation: "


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
) -> Finding:
    """Create a heuristic observation backed by DOM evidence."""
    description = (
        f"{_HEURISTIC_PREFIX}{observation.rstrip('.')}."
        f"{_RECOMMENDATION_PREFIX}{recommendation.rstrip('.')}."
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
    )
