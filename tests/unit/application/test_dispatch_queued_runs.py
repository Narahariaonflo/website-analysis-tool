"""Dispatcher capacity and claim-launch tests."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.use_cases.dispatch_queued_runs import DispatchQueuedRuns
from domain.entities.analysis_run import AnalysisRun
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.support.recording_logger import RecordingLogger


class FakeQueue:
    """In-memory queue double."""

    def __init__(self, run: Optional[AnalysisRun] = None, active: int = 0) -> None:
        self.run = run
        self.active = active
        self.claimed = False

    def count_unfinished(self) -> int:
        return 1 if self.run is not None else 0

    def count_active_leases(self, now: datetime) -> int:
        return self.active

    def claim_run(self, **kwargs: object) -> Optional[AnalysisRun]:
        raise AssertionError("capacity-full dispatch must not claim")


class RecordingLauncher:
    """Record launched jobs."""

    def __init__(self) -> None:
        self.launched: list[tuple[str, str]] = []

    def launch_scan(self, tenant_id: str, run_id: str, worker_id: str = "") -> str:
        self.launched.append((tenant_id, run_id, worker_id))
        return f"job-{run_id}"


def _now() -> datetime:
    return datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_dispatcher_does_not_claim_when_global_capacity_is_full() -> None:
    """Admission stops before saturating the global active-run ceiling."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    queue = FakeQueue(run=run, active=10)
    launcher = RecordingLauncher()
    dispatcher = DispatchQueuedRuns(
        repository=queue,  # type: ignore[arg-type]
        job_launcher=launcher,
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        max_active_runs_global=10,
        lease_seconds=60,
        max_lease_attempts=3,
        application_version="0.1.0",
    )

    result = dispatcher.execute("worker-a", now=_now())

    assert result is None
    assert launcher.launched == []
    assert queue.claimed is False


def test_dispatcher_claims_and_launches_when_capacity_remains() -> None:
    """Eligible work is claimed and handed to an isolated job launcher."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    queue = FakeQueue(run=run, active=0)

    def claim_run(**kwargs: object) -> Optional[AnalysisRun]:
        if queue.claimed:
            return None
        queue.claimed = True
        run.assign_lease("worker-a", _now(), 1, "0.1.0")
        return run

    queue.claim_run = claim_run  # type: ignore[method-assign]
    launcher = RecordingLauncher()
    dispatcher = DispatchQueuedRuns(
        repository=queue,  # type: ignore[arg-type]
        job_launcher=launcher,
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        max_active_runs_global=10,
        lease_seconds=60,
        max_lease_attempts=3,
        application_version="0.1.0",
    )

    job_id = dispatcher.execute("worker-a", now=_now())

    assert job_id == f"job-{run.run_id}"
    assert launcher.launched == [("tenant-a", run.run_id, "worker-a")]
