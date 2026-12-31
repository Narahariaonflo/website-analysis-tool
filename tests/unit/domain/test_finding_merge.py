"""Unit tests for finding merge helpers."""

from uuid import uuid4

from domain.entities.scan_records import Evidence, Finding
from domain.services.finding_merge import merge_findings
from domain.value_objects.enums import (
    EvidenceKind,
    FindingClassification,
    Severity,
    VerificationStatus,
)


def _evidence(page: str) -> Evidence:
    return Evidence(
        evidence_id=str(uuid4()),
        kind=EvidenceKind.DOM,
        page_url=page,
        summary=f"summary-{page}",
    )


def _base(**kwargs: object) -> Finding:
    defaults = {
        "finding_id": "f-1",
        "category": "seo",
        "severity": Severity.LOW,
        "title": "T",
        "description": "D",
        "fingerprint": "seo|missing",
        "evidence": [_evidence("https://example.com/")],
        "location": "",
        "classification": FindingClassification.DIRECT_OBSERVATION,
        "verification_status": VerificationStatus.VERIFIED,
    }
    defaults.update(kwargs)
    return Finding(**defaults)  # type: ignore[arg-type]


def test_merge_findings_combines_screenshot_and_verification() -> None:
    """Merge keeps the strongest verification signal and any screenshot ref."""
    left = _base(
        screenshot_ref=None,
        verification_status=VerificationStatus.UNVERIFIED,
        location="a",
    )
    right = _base(
        finding_id="f-2",
        evidence=[_evidence("https://example.com/about")],
        screenshot_ref="shot.png",
        verification_status=VerificationStatus.VERIFIED,
        location="b",
    )
    merged = merge_findings(left, right, list(right.evidence))
    assert merged.screenshot_ref == "shot.png"
    assert merged.verification_status is VerificationStatus.VERIFIED
    assert merged.location == "a | b"
    assert len(merged.evidence) == 2