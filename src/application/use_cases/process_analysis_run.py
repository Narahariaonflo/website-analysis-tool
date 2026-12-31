"""Drive a run from acceptance through batched inspection and report publication."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import List

from application.orchestration.batch_lifecycle_log import batch_lifecycle_log
from application.orchestration.inspection_batch_store import (
    ensure_batches,
    load_batches,
    persist_batch_artifact,
    set_progress,
    write_batches,
)
from application.reporting.terminal_outcome import TIMEOUT_REASON, apply_terminal_outcome
from application.use_cases.aggregate_inspection_batches import AggregateInspectionBatches
from application.use_cases.plan_analysis_run import PlanAnalysisRun
from application.use_cases.process_inspection_batch import ProcessInspectionBatch
from application.use_cases.publish_run_report import PublishRunReport
from application.use_cases.validate_analysis_run import ValidateAnalysisRun
from domain.entities.analysis_run import AnalysisRun
from domain.entities.analysis_run_record import parse_iso_datetime
from domain.entities.inspection_batch import COMPLETED, FAILED, InspectionBatch, next_incomplete
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import RunState
from domain.value_objects.operational import CoverageStats
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort
from ports.outbound.report_renderer import ReportRendererPort
from ports.outbound.repository import ScanRepositoryPort


class ProcessAnalysisRun:
    """Execute the approved post-accept lifecycle for one analysis run."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        validate_analysis_run: ValidateAnalysisRun,
        plan_analysis_run: PlanAnalysisRun,
        process_inspection_batch: ProcessInspectionBatch,
        aggregate_inspection_batches: AggregateInspectionBatches,
        publish_run_report: PublishRunReport,
        artifact_store: ArtifactStorePort,
        report_renderer: ReportRendererPort,
        logger: StructuredLoggerPort,
        metrics: MetricsPort,
        run_timeout_seconds: int,
        website_run_timeout_seconds: int,
        page_analysis_batch_size: int,
    ) -> None:
        """Store orchestration dependencies."""
        self._repository = repository
        self._validate = validate_analysis_run
        self._plan = plan_analysis_run
        self._batch = process_inspection_batch
        self._aggregate_batches = aggregate_inspection_batches
        self._publish = publish_run_report
        self._artifact_store = artifact_store
        self._report_renderer = report_renderer
        self._logger = logger
        self._metrics = metrics
        self._run_timeout_seconds = run_timeout_seconds
        self._website_run_timeout_seconds = website_run_timeout_seconds
        self._page_analysis_batch_size = page_analysis_batch_size

    def execute(self, tenant_id: str, run_id: str) -> None:
        """Synchronously process one run through report publication."""
        asyncio.run(self._execute_async(tenant_id, run_id))

    async def _execute_async(self, tenant_id: str, run_id: str) -> None:
        """Validate, plan, inspect in batches, aggregate, and publish."""
        started = datetime.now(timezone.utc)
        run = self._require_run(tenant_id, run_id)
        if run.state in {RunState.COMPLETED, RunState.PARTIAL, RunState.FAILED}:
            self._record_outcome(tenant_id, run_id, run.state.value, started)
            return
        if run.state in {RunState.ACCEPTED, RunState.VALIDATING}:
            self._validate.execute(tenant_id, run_id)
            run = self._require_run(tenant_id, run_id)
            if run.state is RunState.FAILED:
                self._record_outcome(tenant_id, run_id, "FAILED", started)
                return
        if run.state is RunState.PLANNING:
            self._plan.execute(tenant_id, run_id)
            run = self._require_run(tenant_id, run_id)
            run.transition_to(RunState.RUNNING)
            self._repository.save_run(run)
        if run.state is RunState.AGGREGATING:
            self._publish.execute(tenant_id, run_id)
            published = self._require_run(tenant_id, run_id)
            self._record_outcome(tenant_id, run_id, published.state.value, started)
            return
        if run.state is not RunState.RUNNING:
            raise ValidationError("run is not ready for evidence collection")
        try:
            await self._inspect_batches(tenant_id, run_id, started)
        finally:
            await self._batch.close_browser(run_id)

    async def _inspect_batches(
        self,
        tenant_id: str,
        run_id: str,
        process_started: datetime,
    ) -> None:
        """Run pending batches, then merge and publish."""
        run = self._require_run(tenant_id, run_id)
        website_started = self._website_started(run)
        self._ensure_batches(run)
        discovery_ms = int(run.summary.get("discovery_duration_ms") or 0)
        while True:
            run = self._require_run(tenant_id, run_id)
            batches = load_batches(run)
            current = next_incomplete(tuple(batches))
            if current is None:
                break
            if datetime.now(timezone.utc) >= website_started + timedelta(
                seconds=self._website_run_timeout_seconds,
            ):
                self._append_limitation(run, "WEBSITE_RUN_TIMEOUT")
                self._repository.save_run(run)
                break
            pages = [page for page in run.pages if page.url in set(current.page_urls)]
            order = {url: index for index, url in enumerate(current.page_urls)}
            pages.sort(key=lambda item: order.get(item.url, 0))
            current.state = "RUNNING"
            current.attempt += 1
            write_batches(run, batches)
            set_progress(run, batches, current.batch_index, "idle")
            self._repository.save_run(run)
            completed_pages = sum(
                int(item.timing.get("pages_completed") or 0)
                for item in batches
                if item.state == COMPLETED
            )
            run.coverage = CoverageStats(
                pages_discovered=run.coverage.pages_discovered,
                pages_eligible=run.coverage.pages_eligible,
                pages_planned=run.coverage.pages_planned,
                pages_scanned=completed_pages,
            )
            deadline = datetime.now(timezone.utc) + timedelta(
                seconds=self._run_timeout_seconds,
            )
            with batch_lifecycle_log(
                self._logger,
                tenant_id,
                run_id,
                current.batch_index,
                current.attempt,
                len(pages),
            ) as lifecycle:
                outcome = await self._batch.execute(
                    tenant_id,
                    run_id,
                    run,
                    pages,
                    current.batch_index,
                    discovery_ms if current.batch_index == 1 else 0,
                    deadline,
                )
                lifecycle.finish(outcome)
            run = self._require_run(tenant_id, run_id)
            batches = load_batches(run)
            stored = next(
                item for item in batches if item.batch_index == current.batch_index
            )
            persist_batch_artifact(
                run,
                stored,
                outcome,
                self._artifact_store,
                self._report_renderer,
            )
            stored.state = outcome.state
            stored.limitations = tuple(outcome.limitations)
            stored.timing = outcome.timing
            write_batches(run, batches)
            set_progress(run, batches, stored.batch_index, "idle")
            self._repository.save_run(run)
            if stored.state == FAILED and not any(
                item.state == COMPLETED for item in batches
            ):
                message = (
                    "timeout during the analysis"
                    if "RUN_TIMEOUT" in outcome.limitations
                    else "no usable evidence after unrecoverable collection failure"
                )
                self._append_limitation(run, outcome.limitations)
                run.set_failure(message)
                self._repository.save_run(run)
                self._logger.error(
                    "analysis_run.failed_no_evidence",
                    {"tenant_id": tenant_id, "scan_run_id": run_id},
                )
                self._record_outcome(tenant_id, run_id, "FAILED", process_started)
                return
        await self._finalize(tenant_id, run_id, process_started)

    def _ensure_batches(self, run: AnalysisRun) -> List[InspectionBatch]:
        """Create batch pointers once after planning."""
        return ensure_batches(run, self._repository, self._page_analysis_batch_size)

    async def _finalize(self, tenant_id: str, run_id: str, started: datetime) -> None:
        """Merge completed batches and publish the operator report."""
        run = self._require_run(tenant_id, run_id)
        batches = load_batches(run)
        completed = [item for item in batches if item.state == COMPLETED]
        if not completed:
            message = "no usable evidence after unrecoverable collection failure"
            if "WEBSITE_RUN_TIMEOUT" in run.summary.get("limitations", []):
                message = TIMEOUT_REASON
            run.set_failure(message)
            self._repository.save_run(run)
            self._record_outcome(tenant_id, run_id, "FAILED", started)
            return
        set_progress(run, batches, batches[-1].batch_index, "merging")
        self._repository.save_run(run)
        extras = list(run.summary.get("limitations", []))
        self._aggregate_batches.execute(run, batches, extras)
        run.coverage = CoverageStats(
            pages_discovered=run.coverage.pages_discovered,
            pages_eligible=run.coverage.pages_eligible,
            pages_planned=run.coverage.pages_planned,
            pages_scanned=sum(
                int(item.timing.get("pages_completed") or 0) for item in completed
            ),
        )
        apply_terminal_outcome(run, batches)
        run.summary = {**run.summary, "aggregation_phase": "rendering"}
        run.transition_to(RunState.AGGREGATING)
        self._repository.save_run(run)
        self._publish.execute(tenant_id, run_id)
        published = self._repository.get_run(tenant_id, run_id)
        outcome = published.state.value if published is not None else "PARTIAL"
        self._logger.info(
            "analysis_run.processed",
            {"tenant_id": tenant_id, "scan_run_id": run_id, "outcome": outcome},
        )
        self._record_outcome(tenant_id, run_id, outcome, started)

    def _website_started(self, run: AnalysisRun) -> datetime:
        """Use a stable site-clock stored on first processing."""
        raw = run.summary.get("website_started_at")
        if raw:
            return parse_iso_datetime(raw)
        stamp = datetime.now(timezone.utc)
        run.summary = {**run.summary, "website_started_at": stamp.isoformat()}
        self._repository.save_run(run)
        return stamp

    def _append_limitation(self, run: AnalysisRun, items) -> None:
        """Append unique limitation codes."""
        if isinstance(items, str):
            items = [items]
        merged = list(run.summary.get("limitations", []))
        for item in items:
            if item not in merged:
                merged.append(item)
        run.summary = {**run.summary, "limitations": merged}

    def _record_outcome(
        self,
        tenant_id: str,
        run_id: str,
        outcome: str,
        started: datetime,
    ) -> None:
        """Emit required run outcome and duration metrics."""
        elapsed_ms = (datetime.now(timezone.utc) - started).total_seconds() * 1000
        dimensions = {
            "tenant_id": tenant_id,
            "scan_run_id": run_id,
            "outcome": outcome,
        }
        self._metrics.increment("analysis_run.outcome", dimensions=dimensions)
        self._metrics.observe(
            "analysis_run.duration_ms",
            elapsed_ms,
            dimensions=dimensions,
        )

    def _require_run(self, tenant_id: str, run_id: str) -> AnalysisRun:
        """Load a run or fail closed."""
        run = self._repository.get_run(tenant_id, run_id)
        if run is None:
            raise ValidationError("run_id not found")
        return run
