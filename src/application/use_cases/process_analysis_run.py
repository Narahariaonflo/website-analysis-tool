"""Drive a run from acceptance through aggregation and report publication."""

from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from application.agents.contracts import PageEvidenceRef
from application.evidence.browser_evidence_collector import BrowserEvidenceCollector
from application.orchestration.agent_execution_coordinator import (
    AgentExecutionCoordinator,
)
from application.orchestration.finding_aggregation import FindingAggregationService
from application.services.assistive_narrative import AssistiveNarrativeService
from application.use_cases.plan_analysis_run import PlanAnalysisRun
from application.use_cases.publish_run_report import PublishRunReport
from application.use_cases.validate_analysis_run import ValidateAnalysisRun
from domain.entities.analysis_run import AnalysisRun
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import AgentTaskStatus, RunState
from domain.value_objects.operational import CoverageStats
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort
from ports.outbound.repository import ScanRepositoryPort


_INFORMATIONAL_LIMITATIONS = frozenset(
    {
        "PSI_DISABLED_BY_DEFAULT",
        "EXTERNAL_LINK_VALIDATION_DISABLED",
        "SCREENSHOT_BUDGET_EXHAUSTED",
        "SCREENSHOT_GAP",
    },
)


class ProcessAnalysisRun:
    """Execute the approved post-accept lifecycle for one analysis run."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        validate_analysis_run: ValidateAnalysisRun,
        plan_analysis_run: PlanAnalysisRun,
        browser_evidence_collector: BrowserEvidenceCollector,
        agent_execution_coordinator: AgentExecutionCoordinator,
        finding_aggregation: FindingAggregationService,
        assistive_narrative: AssistiveNarrativeService,
        publish_run_report: PublishRunReport,
        logger: StructuredLoggerPort,
        metrics: MetricsPort,
        run_timeout_seconds: int,
    ) -> None:
        """Store orchestration dependencies."""
        self._repository = repository
        self._validate = validate_analysis_run
        self._plan = plan_analysis_run
        self._browser_evidence_collector = browser_evidence_collector
        self._coordinator = agent_execution_coordinator
        self._aggregation = finding_aggregation
        self._narrative = assistive_narrative
        self._publish = publish_run_report
        self._logger = logger
        self._metrics = metrics
        self._run_timeout_seconds = run_timeout_seconds

    def execute(self, tenant_id: str, run_id: str) -> None:
        """Synchronously process one run through report publication."""
        asyncio.run(self._execute_async(tenant_id, run_id))

    async def _execute_async(self, tenant_id: str, run_id: str) -> None:
        """Validate, plan, analyze, aggregate, and publish one run."""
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
            evidence_by_url, limitations = await self._collect_evidence(
                tenant_id,
                run_id,
                run,
                started,
            )
            usable = {
                url: ref
                for url, ref in evidence_by_url.items()
                if ref.dom_summary.strip()
            }
            timed_out = "RUN_TIMEOUT" in limitations
            if not usable:
                message = (
                    "timeout during the analysis"
                    if timed_out
                    else "no usable evidence after unrecoverable collection failure"
                )
                merged = list(run.summary.get("limitations", []))
                for item in limitations:
                    if item not in merged:
                        merged.append(item)
                run.summary = {**run.summary, "limitations": merged}
                run.set_failure(message)
                self._repository.save_run(run)
                self._logger.error(
                    "analysis_run.failed_no_evidence",
                    {"tenant_id": tenant_id, "scan_run_id": run_id},
                )
                self._record_outcome(tenant_id, run_id, "FAILED", started)
                return

            planned_pages = [page for page in run.pages if page.url in usable]
            results = await self._coordinator.execute(
                tenant_id=tenant_id,
                run_id=run_id,
                pages=planned_pages,
                preferences=run.preferences,
                evidence_by_url=usable,
                deadline_at=started + timedelta(seconds=self._run_timeout_seconds),
            )
            if any(result.status is AgentTaskStatus.SKIPPED for result in results):
                timed_out = True
                if "RUN_TIMEOUT" not in limitations:
                    limitations.append("RUN_TIMEOUT")
            aggregated = self._aggregation.aggregate(results)
            run = self._require_run(tenant_id, run_id)
            run.add_findings(list(aggregated.findings))
            run.coverage = CoverageStats(
                pages_discovered=run.coverage.pages_discovered,
                pages_eligible=run.coverage.pages_eligible,
                pages_planned=run.coverage.pages_planned,
                pages_scanned=len(usable),
            )
            all_limitations = sorted(
                set(limitations)
                | set(aggregated.limitations)
                | set(run.summary.get("limitations", [])),
            )
            run.summary = {
                **run.summary,
                "limitations": all_limitations,
                "agent_failures": list(aggregated.agent_failures),
                "affected_urls_by_fingerprint": aggregated.affected_urls,
                "narrative": self._narrative.compose(
                    aggregated.findings,
                    all_limitations,
                ),
            }
            material = [
                item for item in all_limitations if item not in _INFORMATIONAL_LIMITATIONS
            ]
            if aggregated.agent_failures or material:
                run.failure_reason = "partial analysis due to agent or coverage limitations"
            if timed_out:
                run.failure_reason = "timeout during the analysis"
            run.transition_to(RunState.AGGREGATING)
            self._repository.save_run(run)
            self._publish.execute(tenant_id, run_id)
            outcome = "PARTIAL" if run.failure_reason else "COMPLETED"
            published = self._repository.get_run(tenant_id, run_id)
            if published is not None:
                outcome = published.state.value
            self._logger.info(
                "analysis_run.processed",
                {"tenant_id": tenant_id, "scan_run_id": run_id, "outcome": outcome},
            )
            self._record_outcome(tenant_id, run_id, outcome, started)
        finally:
            await self._close_browser(run_id)

    async def _close_browser(self, run_id: str) -> None:
        """Release a run-scoped browser session when the collector supports it."""
        closer = getattr(self._browser_evidence_collector, "close_run", None)
        if closer is None:
            return
        result = closer(run_id)
        if inspect.isawaitable(result):
            await result

    async def _collect_evidence(
        self,
        tenant_id: str,
        run_id: str,
        run: AnalysisRun,
        started: datetime,
    ) -> tuple[Dict[str, PageEvidenceRef], List[str]]:
        """Capture page evidence and record coverage gaps."""
        evidence_by_url: Dict[str, PageEvidenceRef] = {}
        limitations: List[str] = list(run.summary.get("limitations", []))
        for page in run.pages:
            if self._deadline_passed(started):
                limitations.append("RUN_TIMEOUT")
                break
            try:
                captured = await self._browser_evidence_collector.collect(
                    tenant_id=tenant_id,
                    run_id=run_id,
                    page_url=page.url,
                    device_profile=run.preferences.device_profile,
                    capture_screenshot=True,
                )
            except ValidationError as exc:
                self._logger.error(
                    "browser_evidence.collection_failed",
                    {
                        "tenant_id": tenant_id,
                        "scan_run_id": run_id,
                        "page_url": page.url,
                        "code": str(exc),
                    },
                )
                limitations.append(f"BROWSER_EVIDENCE_GAP:{page.url}")
                limitations.append(str(exc))
                continue
            evidence_by_url[page.url] = PageEvidenceRef(
                page_url=page.url,
                dom_summary=captured.dom_summary,
                console_events=captured.console_events,
                network_events=captured.network_events,
                discovered_links=captured.discovered_links,
                screenshot_ref=captured.screenshot_ref,
            )
            limitations.extend(captured.limitations)
            if (
                "SCREENSHOT_BUDGET_EXHAUSTED" in captured.limitations
            ):
                self._metrics.increment(
                    "budget.exhausted",
                    dimensions={
                        "tenant_id": tenant_id,
                        "scan_run_id": run_id,
                        "resource": "screenshots",
                    },
                )
            elif captured.screenshot_ref is None:
                limitations.append("SCREENSHOT_GAP")
            run.coverage = CoverageStats(
                pages_discovered=run.coverage.pages_discovered,
                pages_eligible=run.coverage.pages_eligible,
                pages_planned=run.coverage.pages_planned,
                pages_scanned=len(evidence_by_url),
            )
            self._repository.save_run(run)
        return evidence_by_url, limitations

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

    def _deadline_passed(self, started: datetime) -> bool:
        """Return True when the run wall-clock budget is exhausted."""
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        return elapsed >= self._run_timeout_seconds

    def _require_run(self, tenant_id: str, run_id: str) -> AnalysisRun:
        """Load a run or fail closed."""
        run = self._repository.get_run(tenant_id, run_id)
        if run is None:
            raise ValidationError("run_id not found")
        return run
