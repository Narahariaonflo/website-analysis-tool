"""Use case for reading run status."""

from __future__ import annotations

from application.dto.analysis import (
    RunCoverage,
    RunProgress,
    RunStatusResponse,
    SafeFailure,
)
from application.orchestration.agent_task_progress import progress_for_status
from domain.exceptions.errors import ValidationError
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.repository import ScanRepositoryPort


class GetRunStatus:
    """Return a simplified view of a run."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        logger: StructuredLoggerPort,
    ) -> None:
        """Store repository dependency."""
        self._repository = repository
        self._logger = logger

    def execute(self, tenant_id: str, run_id: str) -> RunStatusResponse:
        """Load and shape run status data."""
        run = self._repository.get_run(tenant_id, run_id)
        if run is None:
            self._logger.error("analysis_run.not_found", {"scan_run_id": run_id})
            raise ValidationError("run_id not found")
        self._logger.info(
            "analysis_run.status_read",
            {
                "tenant_id": run.tenant_id,
                "scan_run_id": run.run_id,
                "state": run.state.value,
            },
        )
        progress = run.summary or {}
        current_batch = int(progress.get("current_batch") or 0)
        batches_total = int(progress.get("batches_total") or 0)
        batches_completed = int(progress.get("batches_completed") or 0)
        tasks = progress_for_status(run)
        return RunStatusResponse(
            run_id=run.run_id,
            state=run.state.value,
            target_url=run.target_url.value,
            progress=RunProgress(
                pages_planned=len(run.pages),
                pages_completed=run.coverage.pages_scanned,
                agent_tasks_planned=tasks.planned,
                agent_tasks_completed=tasks.completed,
                findings_count=len(run.findings),
                current_batch=current_batch,
                batches_completed=batches_completed,
                batches_total=batches_total,
                aggregation_phase=str(progress.get("aggregation_phase") or "idle"),
                agent_tasks_failed=tasks.failed,
                agent_tasks_skipped=tasks.skipped,
                current_batch_agent_tasks_planned=tasks.current_batch_planned,
                current_batch_agent_tasks_completed=tasks.current_batch_completed,
                current_batch_agent_tasks_failed=tasks.current_batch_failed,
                current_batch_agent_tasks_skipped=tasks.current_batch_skipped,
            ),
            coverage=RunCoverage(
                pages_discovered=run.coverage.pages_discovered,
                pages_eligible=run.coverage.pages_eligible,
                pages_scanned=run.coverage.pages_scanned,
                pages_failed=int(
                    (run.summary.get("scan_coverage") or {}).get("pages_failed") or 0
                ),
            ),
            limitations=tuple(run.summary.get("limitations", [])),
            agent_failures=tuple(run.summary.get("agent_failures", [])),
            failure=(
                SafeFailure(
                    code=(
                        "RUN_TIMEOUT"
                        if run.failure_reason == "timeout during the analysis"
                        else "RUN_FAILED"
                    ),
                    message=run.failure_reason,
                )
                if run.failure_reason
                else None
            ),
            created_at=run.created_at.isoformat(),
            updated_at=run.updated_at.isoformat(),
            report_ready=bool(run.artifacts),
        )
