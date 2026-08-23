"""Background scan-job launcher for docker and production dispatch."""

from __future__ import annotations

from threading import Thread

from application.use_cases.run_scan_worker import RunScanWorker


class ThreadedJobLauncher:
    """Start one claimed run on a daemon thread and return immediately."""

    def __init__(self, run_scan_worker: RunScanWorker) -> None:
        """Store the isolated worker use case."""
        self._worker = run_scan_worker

    def launch_scan(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str = "",
    ) -> str:
        """Claim processing in the background without blocking the dispatcher."""
        owner = worker_id or run_id
        thread = Thread(
            target=self._worker.execute,
            args=(tenant_id, run_id, owner),
            daemon=True,
            name=f"orca-scan-{run_id}",
        )
        thread.start()
        return run_id
