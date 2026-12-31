"""Merge duplicate findings without losing location or evidence metadata."""

from __future__ import annotations

from domain.entities.scan_records import Evidence, Finding
from domain.value_objects.enums import VerificationStatus


def merge_locations(left: str, right: str) -> str:
    """Combine distinct element hints from merged findings."""
    parts: list[str] = []
    for raw in (left, right):
        for piece in str(raw or "").split(" | "):
            piece = piece.strip()
            if piece and piece not in parts:
                parts.append(piece)
    return " | ".join(parts)


def _prefer_text(primary: str, fallback: str) -> str:
    primary = str(primary or "").strip()
    if primary:
        return primary
    return str(fallback or "").strip()


def _merge_verification(
    left: VerificationStatus,
    right: VerificationStatus,
) -> VerificationStatus:
    if left is VerificationStatus.VERIFIED or right is VerificationStatus.VERIFIED:
        return VerificationStatus.VERIFIED
    if left is VerificationStatus.UNVERIFIED or right is VerificationStatus.UNVERIFIED:
        return VerificationStatus.UNVERIFIED
    return VerificationStatus.NOT_APPLICABLE


def merge_findings(
    existing: Finding,
    incoming: Finding,
    extra_evidence: list[Evidence],
) -> Finding:
    """Return one finding with merged evidence and preserved location hints."""
    return Finding(
        finding_id=existing.finding_id,
        category=existing.category,
        severity=existing.severity,
        title=existing.title,
        description=existing.description,
        fingerprint=existing.fingerprint,
        evidence=list(existing.evidence) + list(extra_evidence),
        confidence=max(existing.confidence, incoming.confidence),
        location=merge_locations(existing.location, incoming.location),
        classification=existing.classification,
        screenshot_ref=existing.screenshot_ref or incoming.screenshot_ref,
        reproduction_steps=_prefer_text(
            existing.reproduction_steps,
            incoming.reproduction_steps,
        ),
        business_impact=_prefer_text(existing.business_impact, incoming.business_impact),
        technical_impact=_prefer_text(
            existing.technical_impact,
            incoming.technical_impact,
        ),
        recommended_fix=_prefer_text(existing.recommended_fix, incoming.recommended_fix),
        detection_method=_prefer_text(existing.detection_method, incoming.detection_method),
        verification_status=_merge_verification(
            existing.verification_status,
            incoming.verification_status,
        ),
    )