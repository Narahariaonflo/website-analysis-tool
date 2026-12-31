"""Domain entities for scan runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from domain.entities.scan_records import (
    Evidence,
    Finding,
    PageTarget,
    ReportArtifact,
)
from domain.exceptions.errors import ValidationError
from domain.services.state_machine import validate_transition
from domain.value_objects.enums import ReportFormat, RunState
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from domain.value_objects.work_lease import WorkLease

__all__ = [
    "AnalysisRun",
    "Evidence",
    "Finding",
    "PageTarget",
    "ReportArtifact",
]


@dataclass
class AnalysisRun:
    """Aggregate root for one analysis request."""

    target_url: TargetUrl
    preferences: ScanPreferences
    tenant_id: str
    run_id: str = field(default_factory=lambda: str(uuid4()))
    state: RunState = RunState.ACCEPTED
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pages: list[PageTarget] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    artifacts: list[ReportArtifact] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    coverage: CoverageStats = field(default_factory=CoverageStats)
    failure_reason: Optional[str] = None
    version: int = 1
    lease: Optional[WorkLease] = None

    def __post_init__(self) -> None:
        """Require an authenticated tenant scope for every run."""
        if not self.tenant_id.strip():
            raise ValidationError("tenant_id must not be empty")
        if self.version < 1:
            raise ValidationError("run version must be >= 1")

    def transition_to(self, state: RunState) -> None:
        """Move the run through an approved lifecycle transition."""
        if state is RunState.FAILED:
            raise ValidationError("failed transitions require set_failure with a reason")
        validate_transition(self.state, state)
        self.state = state
        self.updated_at = datetime.now(timezone.utc)

    def set_failure(self, reason: str) -> None:
        """Mark the run as failed with a terminal reason."""
        if not reason.strip():
            raise ValidationError("failure reason must not be empty")
        validate_transition(self.state, RunState.FAILED)
        self.failure_reason = reason
        self.state = RunState.FAILED
        self.lease = None
        self.updated_at = datetime.now(timezone.utc)

    def add_pages(self, pages: list[PageTarget]) -> None:
        """Attach planned pages to the run."""
        self.pages.extend(pages)
        self.updated_at = datetime.now(timezone.utc)

    def add_findings(self, findings: list[Finding]) -> None:
        """Attach normalized findings to the run."""
        self.findings.extend(findings)
        self.updated_at = datetime.now(timezone.utc)

    def add_artifact(self, artifact: ReportArtifact) -> None:
        """Attach a published report artifact."""
        self.artifacts.append(artifact)
        self.updated_at = datetime.now(timezone.utc)

    def assign_lease(
        self,
        owner_id: str,
        expires_at: datetime,
        attempt: int,
        application_version: str,
    ) -> None:
        """Grant an exclusive processing lease to one worker."""
        self.lease = WorkLease(
            owner_id=owner_id,
            expires_at=expires_at,
            attempt=attempt,
            application_version=application_version,
        )
        self.updated_at = datetime.now(timezone.utc)

    def extend_lease(self, owner_id: str, expires_at: datetime) -> None:
        """Heartbeat an owned lease without incrementing the attempt count."""
        if self.lease is None or self.lease.owner_id != owner_id:
            raise ValidationError("lease owner mismatch")
        self.lease = WorkLease(
            owner_id=owner_id,
            expires_at=expires_at,
            attempt=self.lease.attempt,
            application_version=self.lease.application_version,
        )
        self.updated_at = datetime.now(timezone.utc)

    def finalize(self) -> None:
        """Close the run as completed or partial."""
        formats = {artifact.format for artifact in self.artifacts}
        required = {ReportFormat.HTML, ReportFormat.MARKDOWN, ReportFormat.PDF}
        if formats != required:
            raise ValidationError(
                "completed or partial runs need HTML, Markdown, and PDF reports",
            )
        if any(artifact.run_id != self.run_id for artifact in self.artifacts):
            raise ValidationError("report artifacts must belong to the analysis run")
        target = RunState.PARTIAL if self.failure_reason else RunState.COMPLETED
        self.transition_to(target)
        self.lease = None

    def to_record(self) -> dict[str, Any]:
        """Serialize the run for persistence."""
        from domain.entities.analysis_run_record import run_to_record

        return run_to_record(self)

    @classmethod
    def from_record(cls, payload: dict[str, Any]) -> "AnalysisRun":
        """Rebuild a run from persisted data."""
        from domain.entities.analysis_run_record import run_from_record

        return run_from_record(payload)
