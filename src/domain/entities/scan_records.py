"""Immutable finding, page, and artifact records owned by an analysis run."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import (
    EvidenceKind,
    FindingClassification,
    PageEligibilityStatus,
    ReportFormat,
    Severity,
    VerificationStatus,
)
from domain.value_objects.scan import TargetUrl


@dataclass(frozen=True)
class Evidence:
    """Evidence attached to a finding."""

    evidence_id: str
    kind: EvidenceKind
    page_url: str
    summary: str
    artifact_ref: Optional[str] = None

    def __post_init__(self) -> None:
        """Require evidence identity, location, and a non-empty safe summary."""
        if not self.evidence_id.strip():
            raise ValidationError("evidence_id must not be empty")
        TargetUrl(self.page_url)
        if not self.summary.strip():
            raise ValidationError("evidence summary must not be empty")


@dataclass(frozen=True)
class Finding:
    """Normalized website issue."""

    finding_id: str
    category: str
    severity: Severity
    title: str
    description: str
    fingerprint: str
    evidence: list[Evidence]
    confidence: float = 1.0
    location: str = ""
    classification: FindingClassification = FindingClassification.DIRECT_OBSERVATION
    screenshot_ref: Optional[str] = None
    reproduction_steps: str = ""
    business_impact: str = ""
    technical_impact: str = ""
    recommended_fix: str = ""
    detection_method: str = ""
    verification_status: VerificationStatus = VerificationStatus.NOT_APPLICABLE

    def __post_init__(self) -> None:
        """Enforce evidence-first findings."""
        if not self.evidence:
            raise ValidationError("findings must contain evidence")
        if not self.fingerprint.strip():
            raise ValidationError("finding fingerprint must not be empty")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValidationError("finding confidence must be between 0.0 and 1.0")


@dataclass(frozen=True)
class PageTarget:
    """Page queued for analysis."""

    url: str
    depth: int
    source_url: Optional[str] = None
    eligibility_status: PageEligibilityStatus = PageEligibilityStatus.ELIGIBLE

    def __post_init__(self) -> None:
        """Validate page depth and URL."""
        TargetUrl(self.url)
        if self.depth < 0:
            raise ValidationError("page depth must be >= 0")


@dataclass(frozen=True)
class ReportArtifact:
    """Published HTML or Markdown report."""

    artifact_id: str
    run_id: str
    format: ReportFormat
    storage_ref: str
    checksum: str
    retention_until: Optional[datetime] = None

    def __post_init__(self) -> None:
        """Require complete immutable artifact identity and integrity metadata."""
        if not self.artifact_id.strip() or not self.run_id.strip():
            raise ValidationError("report artifact IDs must not be empty")
        if not self.storage_ref.strip():
            raise ValidationError("report storage_ref must not be empty")
        if not self.checksum.strip():
            raise ValidationError("report checksum must not be empty")
