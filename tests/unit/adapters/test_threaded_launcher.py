"""Background job launcher tests."""

from __future__ import annotations

from threading import Event
from time import sleep

from adapters.inbound.jobs.threaded_launcher import ThreadedJobLauncher


class BlockingWorker:
    """Block until the test releases the run."""

    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()
        self.calls: list[tuple[str, str, str]] = []

    def execute(self, tenant_id: str, run_id: str, worker_id: str) -> None:
        self.calls.append((tenant_id, run_id, worker_id))
        self.started.set()
        self.release.wait(timeout=2)


def test_threaded_launcher_returns_before_the_worker_finishes() -> None:
    """Dispatcher poll must not wait on in-process scan execution."""
    worker = BlockingWorker()
    launcher = ThreadedJobLauncher(worker)

    job_id = launcher.launch_scan("tenant-a", "run-1", "worker-a")

    assert job_id == "run-1"
    assert worker.started.wait(timeout=2)
    assert worker.calls == [("tenant-a", "run-1", "worker-a")]
    worker.release.set()
    sleep(0.05)
