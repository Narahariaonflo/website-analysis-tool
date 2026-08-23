"""Claim queued runs under global capacity and launch isolated workers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from ports.outbound.job_launcher import JobLauncherPort
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort
from ports.outbound.repository import ScanRepositoryPort


class DispatchQueuedRuns:
    """Durable dispatcher: admit, claim, and launch at most one scan job."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        job_launcher: JobLauncherPort,
        logger: StructuredLoggerPort,
        metrics: MetricsPort,
        max_active_runs_global: int,
        lease_seconds: int,
        max_lease_attempts: int,
        application_version: str,
    ) -> None:
        """Store queue, launch, and capacity dependencies."""
        self._repository = repository
        self._job_launcher = job_launcher
        self._logger = logger
        self._metrics = metrics
        self._max_active_runs_global = max_active_runs_global
        self._lease_seconds = lease_seconds
        self._max_lease_attempts = max_lease_attempts
        self._application_version = application_version

    def execute(
        self,
        worker_id: str,
        now: Optional[datetime] = None,
    ) -> Optional[str]:
        """Claim one eligible run when global capacity remains."""
        clock = now or datetime.now(timezone.utc)
        active = self._repository.count_active_leases(clock)
        queued = self._repository.count_unfinished()
        self._metrics.observe(
            "dispatch.active_runs",
            float(active),
            dimensions={"outcome": "observed"},
        )
        self._metrics.observe(
            "dispatch.queue_depth",
            float(queued),
            dimensions={"outcome": "observed"},
        )
        if active >= self._max_active_runs_global:
            self._logger.info(
                "dispatch.capacity_full",
                {"active_runs": active, "max_active_runs": self._max_active_runs_global},
            )
            return None
        claimed = self._repository.claim_run(
            worker_id=worker_id,
            application_version=self._application_version,
            lease_seconds=self._lease_seconds,
            now=clock,
            max_attempts=self._max_lease_attempts,
        )
        if claimed is None:
            return None
        job_id = self._job_launcher.launch_scan(
            claimed.tenant_id,
            claimed.run_id,
            worker_id,
        )
        self._metrics.increment(
            "dispatch.claimed",
            dimensions={
                "tenant_id": claimed.tenant_id,
                "scan_run_id": claimed.run_id,
                "outcome": "claimed",
            },
        )
        self._logger.info(
            "dispatch.claimed",
            {
                "tenant_id": claimed.tenant_id,
                "scan_run_id": claimed.run_id,
                "job_id": job_id,
                "lease_attempt": claimed.lease.attempt if claimed.lease else 0,
            },
        )
        return job_id
