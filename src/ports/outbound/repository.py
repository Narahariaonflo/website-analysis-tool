"""Repository ports."""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol, Sequence

from domain.entities.analysis_run import AnalysisRun


class ScanRepositoryPort(Protocol):
    """Persistence contract for scan runs and the durable work queue."""

    def save_run(self, run: AnalysisRun) -> None:
        """Persist a scan run."""

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        """Load a scan run only within the authenticated tenant scope."""

    def ping(self) -> None:
        """Verify the backing store is reachable."""

    def count_unfinished(self) -> int:
        """Count non-terminal runs for global admission."""

    def count_active_leases(self, now: datetime) -> int:
        """Count runs whose leases have not expired."""

    def claim_run(
        self,
        worker_id: str,
        application_version: str,
        lease_seconds: int,
        now: datetime,
        max_attempts: int,
    ) -> Optional[AnalysisRun]:
        """Claim one eligible run with a short exclusive lease."""

    def heartbeat(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str,
        now: datetime,
        lease_seconds: int,
    ) -> None:
        """Extend a live lease owned by the calling worker."""

    def list_runs(self) -> Sequence[AnalysisRun]:
        """Load all runs for retention and restore reconciliation."""

    def delete_run(self, tenant_id: str, run_id: str) -> None:
        """Idempotently delete one run's metadata."""
