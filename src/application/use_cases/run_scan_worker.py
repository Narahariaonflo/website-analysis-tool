"""Process one claimed analysis run as an isolated scan worker."""

from __future__ import annotations

import traceback
from datetime import datetime, timezone
from threading import Event, Thread
from typing import Mapping, Optional

from application.use_cases.process_analysis_run import ProcessAnalysisRun
from domain.exceptions.errors import ValidationError
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.repository import ScanRepositoryPort


class RunScanWorker:
    """Heartbeat a claimed lease then execute the run lifecycle."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        process_analysis_run: ProcessAnalysisRun,
        logger: StructuredLoggerPort,
        lease_seconds: int,
    ) -> None:
        """Store worker dependencies."""
        self._repository = repository
        self._process = process_analysis_run
        self._logger = logger
        self._lease_seconds = lease_seconds

    def execute(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str,
        now: Optional[datetime] = None,
    ) -> None:
        """Extend the owned lease for the full process lifetime."""
        clock = now or datetime.now(timezone.utc)
        run = self._repository.get_run(tenant_id, run_id)
        if run is None:
            raise ValidationError("run_id not found")
        if run.lease is None or run.lease.owner_id != worker_id:
            raise ValidationError("lease owner mismatch")
        self._heartbeat(tenant_id, run_id, worker_id, clock)
        self._logger.info(
            "scan_worker.started",
            {"tenant_id": tenant_id, "scan_run_id": run_id, "worker_id": worker_id},
        )
        stop = Event()
        beater = Thread(
            target=self._heartbeat_until_stop,
            args=(tenant_id, run_id, worker_id, stop),
            daemon=True,
            name=f"orca-lease-{run_id}",
        )
        beater.start()
        context = {"tenant_id": tenant_id, "scan_run_id": run_id, "worker_id": worker_id}
        try:
            self._process.execute(tenant_id, run_id)
        except BaseException as exc:
            self._logger.error(
                "scan_worker.failed",
                {
                    **context,
                    "cause_type": type(exc).__name__,
                    "cause_message": str(exc),
                    "traceback": traceback.format_exc(),
                },
            )
            raise
        finally:
            stop.set()
        self._logger.info("scan_worker.finished", context)

    def _heartbeat_until_stop(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str,
        stop: Event,
    ) -> None:
        """Refresh the lease about twice per lease window until processing ends."""
        interval = max(self._lease_seconds / 2, 1)
        context = {"tenant_id": tenant_id, "scan_run_id": run_id, "worker_id": worker_id}
        beats = 0
        while not stop.wait(interval):
            try:
                self._heartbeat(
                    tenant_id,
                    run_id,
                    worker_id,
                    datetime.now(timezone.utc),
                )
            except ValidationError as exc:
                self._log_heartbeat_exit(
                    "scan_worker.heartbeat_rejected", context, beats, exc, include_trace=False,
                )
                return
            except Exception as exc:
                self._log_heartbeat_exit(
                    "scan_worker.heartbeat_failed", context, beats, exc, include_trace=True,
                )
                return
            beats += 1
            self._logger.info("scan_worker.heartbeat_ok", {**context, "beats": beats})
        self._logger.info(
            "scan_worker.heartbeat_exited",
            {**context, "reason": "stop_requested", "beats": beats},
        )

    def _log_heartbeat_exit(
        self,
        event: str,
        context: Mapping[str, str],
        beats: int,
        exc: BaseException,
        include_trace: bool,
    ) -> None:
        """Record why the heartbeat thread stopped refreshing the lease."""
        payload = {
            **context,
            "beats": beats,
            "cause_type": type(exc).__name__,
            "cause_message": str(exc),
        }
        if include_trace:
            payload["traceback"] = traceback.format_exc()
        log = self._logger.error if include_trace else self._logger.warning
        log(event, payload)

    def _heartbeat(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str,
        clock: datetime,
    ) -> None:
        """Extend the owned lease."""
        self._repository.heartbeat(
            tenant_id,
            run_id,
            worker_id,
            clock,
            self._lease_seconds,
        )
