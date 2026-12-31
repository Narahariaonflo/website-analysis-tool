"""Scan-worker heartbeat wrapper tests."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import pytest

from application.use_cases.run_scan_worker import RunScanWorker
from domain.entities.analysis_run import AnalysisRun
from domain.exceptions.errors import ValidationError
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.support.recording_logger import RecordingLogger


class FakeProcess:
    """Record process execution."""

    def __init__(self) -> None:
        self.called: Optional[tuple[str, str]] = None

    def execute(self, tenant_id: str, run_id: str) -> None:
        self.called = (tenant_id, run_id)


class FakeRepo:
    """Lease-aware repository double."""

    def __init__(self, run: Optional[AnalysisRun]) -> None:
        self.run = run
        self.heartbeats = 0

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        if self.run and self.run.tenant_id == tenant_id and self.run.run_id == run_id:
            return self.run
        return None

    def heartbeat(self, *args: object, **kwargs: object) -> None:
        self.heartbeats += 1


def test_scan_worker_heartbeats_then_processes() -> None:
    """A claimed run is heartbeated before processing."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    run.assign_lease("worker-a", datetime.now(timezone.utc), 1, "0.1.0")
    process = FakeProcess()
    repo = FakeRepo(run)
    worker = RunScanWorker(repo, process, RecordingLogger(), lease_seconds=60)

    worker.execute("tenant-a", run.run_id, "worker-a")

    assert repo.heartbeats >= 1
    assert process.called == ("tenant-a", run.run_id)


def test_scan_worker_heartbeats_during_slow_process() -> None:
    """Lease refresh continues while the run is still processing."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    run.assign_lease("worker-a", datetime.now(timezone.utc), 1, "0.1.0")

    class SlowProcess:
        def execute(self, tenant_id: str, run_id: str) -> None:
            import time

            del tenant_id, run_id
            time.sleep(1.2)

    repo = FakeRepo(run)
    worker = RunScanWorker(repo, SlowProcess(), RecordingLogger(), lease_seconds=1)
    worker.execute("tenant-a", run.run_id, "worker-a")
    assert repo.heartbeats >= 2


def test_scan_worker_rejects_missing_or_foreign_lease() -> None:
    """Workers cannot process runs they do not own."""
    process = FakeProcess()
    worker = RunScanWorker(FakeRepo(None), process, RecordingLogger(), 60)
    with pytest.raises(ValidationError, match="not found"):
        worker.execute("tenant-a", "missing", "worker-a")

    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    worker = RunScanWorker(FakeRepo(run), process, RecordingLogger(), 60)
    with pytest.raises(ValidationError, match="lease owner mismatch"):
        worker.execute("tenant-a", run.run_id, "worker-a")


def _leased_run() -> AnalysisRun:
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    run.assign_lease("worker-a", datetime.now(timezone.utc), 1, "0.1.0")
    return run


def test_heartbeat_logs_each_beat_and_clean_exit() -> None:
    """Heartbeat progress and the stop-requested exit are visible in logs."""
    import time

    class SlowProcess:
        def execute(self, tenant_id: str, run_id: str) -> None:
            del tenant_id, run_id
            time.sleep(1.2)

    run = _leased_run()
    logger = RecordingLogger()
    RunScanWorker(FakeRepo(run), SlowProcess(), logger, lease_seconds=1).execute(
        "tenant-a", run.run_id, "worker-a",
    )
    deadline = time.monotonic() + 3
    while not logger.events_named("scan_worker.heartbeat_exited") and time.monotonic() < deadline:
        time.sleep(0.05)
    assert logger.events_named("scan_worker.heartbeat_ok")
    exited = logger.events_named("scan_worker.heartbeat_exited")
    assert exited and exited[0]["reason"] == "stop_requested"
    assert logger.events_named("scan_worker.finished")


@pytest.mark.parametrize(
    ("error", "event"),
    [
        (ValidationError("lease lost"), "scan_worker.heartbeat_rejected"),
        (RuntimeError("db down"), "scan_worker.heartbeat_failed"),
    ],
)
def test_heartbeat_exit_on_failure_is_logged(error: Exception, event: str) -> None:
    """A heartbeat thread that stops refreshing the lease must say why."""
    import time

    class FailingRepo(FakeRepo):
        def heartbeat(self, *args: object, **kwargs: object) -> None:
            self.heartbeats += 1
            if self.heartbeats > 1:
                raise error

    class SlowProcess:
        def execute(self, tenant_id: str, run_id: str) -> None:
            del tenant_id, run_id
            time.sleep(1.5)

    run = _leased_run()
    logger = RecordingLogger()
    RunScanWorker(FailingRepo(run), SlowProcess(), logger, lease_seconds=1).execute(
        "tenant-a", run.run_id, "worker-a",
    )
    records = logger.events_named(event)
    assert len(records) == 1
    assert records[0]["cause_type"] == type(error).__name__
    assert records[0]["scan_run_id"] == run.run_id
    assert ("traceback" in records[0]) == (event == "scan_worker.heartbeat_failed")


def test_worker_failure_is_logged_and_reraised() -> None:
    """An interrupted worker leaves a failure log, and the error still propagates."""

    class BoomProcess:
        def execute(self, tenant_id: str, run_id: str) -> None:
            raise RuntimeError("interrupted")

    run = _leased_run()
    logger = RecordingLogger()
    worker = RunScanWorker(FakeRepo(run), BoomProcess(), logger, lease_seconds=60)
    with pytest.raises(RuntimeError, match="interrupted"):
        worker.execute("tenant-a", run.run_id, "worker-a")
    failed = logger.events_named("scan_worker.failed")
    assert len(failed) == 1 and failed[0]["cause_type"] == "RuntimeError"
    assert not logger.events_named("scan_worker.finished")
