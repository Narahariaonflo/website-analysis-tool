"""Expire artifacts and run metadata according to named retention windows."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from domain.exceptions.errors import ValidationError
from domain.services.work_queue import TERMINAL_RUN_STATES
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort
from ports.outbound.repository import ScanRepositoryPort


class ExpireRetainedData:
    """Idempotent retention cleanup for reports, evidence refs, and metadata."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        artifact_store: ArtifactStorePort,
        logger: StructuredLoggerPort,
        metrics: MetricsPort,
        artifact_retention_days: int,
        report_retention_days: int,
        metadata_retention_days: int,
    ) -> None:
        """Store retention windows and persistence ports."""
        self._repository = repository
        self._artifact_store = artifact_store
        self._logger = logger
        self._metrics = metrics
        self._artifact_retention_days = artifact_retention_days
        self._report_retention_days = report_retention_days
        self._metadata_retention_days = metadata_retention_days

    def execute(self, now: Optional[datetime] = None) -> int:
        """Delete expired objects and metadata; return deleted run count."""
        clock = now or datetime.now(timezone.utc)
        deleted = 0
        for run in self._repository.list_runs():
            evidence_deadline = run.created_at + timedelta(
                days=self._artifact_retention_days,
            )
            report_deadline = run.created_at + timedelta(
                days=self._report_retention_days,
            )
            metadata_deadline = run.created_at + timedelta(
                days=self._metadata_retention_days,
            )
            if clock >= evidence_deadline:
                self._delete_evidence(run)
            if clock >= report_deadline:
                for artifact in run.artifacts:
                    deadline = artifact.retention_until or report_deadline
                    if clock >= deadline:
                        self._delete_ref(artifact.storage_ref)
            if run.state in TERMINAL_RUN_STATES and clock >= metadata_deadline:
                self._artifact_store.delete_prefix(run.tenant_id, run.run_id)
                self._repository.delete_run(run.tenant_id, run.run_id)
                deleted += 1
                self._logger.info(
                    "retention.run_deleted",
                    {"tenant_id": run.tenant_id, "scan_run_id": run.run_id},
                )
        if deleted:
            self._metrics.increment(
                "retention.deleted",
                value=float(deleted),
                dimensions={"outcome": "deleted"},
            )
        return deleted

    def _delete_evidence(self, run: object) -> None:
        """Delete evidence object refs without removing report objects."""
        for finding in getattr(run, "findings", ()):
            for evidence in finding.evidence:
                if evidence.artifact_ref:
                    self._delete_ref(evidence.artifact_ref)

    def _delete_ref(self, storage_ref: str) -> None:
        """Idempotently delete one object; missing refs are already expired."""
        try:
            self._artifact_store.delete_reference(storage_ref)
        except ValidationError:
            return
