"""Execute one inspection batch: parallel evidence, agents, persist payload."""

from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence

from application.agent_services.cached_link_check import CachedLinkCheck
from application.discovery.limitations import PLANNING_TIMEOUT
from application.agents.contracts import PageEvidenceRef
from application.evidence.layout_metrics_snapshot import layout_metrics_from_json
from application.evidence.browser_evidence_collector import BrowserEvidenceCollector
from application.orchestration.agent_execution_coordinator import (
    AgentExecutionCoordinator,
)
from application.orchestration.agent_task_progress import (
    finish_batch_on_run,
    record_task_on_run,
    start_batch_on_run,
)
from application.orchestration.bounded_page_tasks import run_bounded_until_failure
from application.orchestration.finding_aggregation import FindingAggregationService
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.entities.analysis_run_record import finding_to_record
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import AgentKind, AgentTaskStatus
from domain.value_objects.operational import CoverageStats
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort
from ports.outbound.repository import ScanRepositoryPort


@dataclass
class BatchExecutionResult:
    """Outcome of one inspection batch before artifact persistence."""

    state: str
    findings: list
    limitations: List[str]
    agent_failures: List[str]
    pages_completed: int
    pages_failed: int
    usable: Dict[str, PageEvidenceRef]
    timing: dict
    payload: dict


class ProcessInspectionBatch:
    """Capture and analyze one slice of planned pages."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        browser_evidence_collector: BrowserEvidenceCollector,
        agent_execution_coordinator: AgentExecutionCoordinator,
        finding_aggregation: FindingAggregationService,
        logger: StructuredLoggerPort,
        metrics: MetricsPort,
        run_timeout_seconds: int,
        max_parallel_pages: int,
        capture_screenshots: bool,
        link_cache: Optional[CachedLinkCheck] = None,
    ) -> None:
        """Store batch processing dependencies."""
        self._repository = repository
        self._browser_evidence_collector = browser_evidence_collector
        self._coordinator = agent_execution_coordinator
        self._aggregation = finding_aggregation
        self._logger = logger
        self._metrics = metrics
        self._max_parallel_pages = max(1, int(max_parallel_pages))
        self._capture_screenshots = capture_screenshots
        self._link_cache = link_cache

    async def execute(
        self,
        tenant_id: str,
        run_id: str,
        run: AnalysisRun,
        pages: Sequence[PageTarget],
        batch_index: int,
        discovery_duration_ms: int,
        deadline_at: datetime,
    ) -> BatchExecutionResult:
        """Collect evidence and run agents for `pages` under the batch deadline."""
        batch_started = time.perf_counter()
        start_batch_on_run(run, len(pages))
        self._repository.save_run(run)
        evidence_started = time.perf_counter()
        evidence_by_url, page_durations, limitations, pages_failed = (
            await self.collect_evidence(
                tenant_id,
                run_id,
                run,
                pages,
                deadline_at,
            )
        )
        evidence_ms = int((time.perf_counter() - evidence_started) * 1000)
        usable = {
            url: ref
            for url, ref in evidence_by_url.items()
            if ref.dom_summary.strip()
        }
        agent_started = time.perf_counter()
        results = ()
        if usable:
            planned = [page for page in pages if page.url in usable]
            run_limitations = [str(item) for item in run.summary.get("limitations", [])]
            if PLANNING_TIMEOUT in run_limitations:
                # Planning already timed out; do not add multi-second Lighthouse CLI work.
                lighthouse_sample: Optional[frozenset[str]] = frozenset()
            elif "lighthouse_measured_urls" in run.summary:
                lighthouse_sample = frozenset(
                    str(url) for url in run.summary["lighthouse_measured_urls"]
                )
            else:
                lighthouse_sample = None
            results = await self._coordinator.execute(
                tenant_id=tenant_id,
                run_id=run_id,
                pages=planned,
                preferences=run.preferences,
                evidence_by_url=usable,
                deadline_at=deadline_at,
                on_task_finished=lambda result: record_task_on_run(
                    run,
                    result.status,
                    self._repository,
                ),
                lighthouse_sample_urls=lighthouse_sample,
            )
        agent_ms = int((time.perf_counter() - agent_started) * 1000)
        if any(result.status is AgentTaskStatus.SKIPPED for result in results):
            if "RUN_TIMEOUT" not in limitations:
                limitations.append("RUN_TIMEOUT")
        aggregated = self._aggregation.aggregate(results)
        all_limitations = sorted(set(limitations) | set(aggregated.limitations))
        hits, misses = (0, 0)
        if self._link_cache is not None:
            hits, misses = self._link_cache.snapshot()
        timing = {
            "batch_duration_ms": int((time.perf_counter() - batch_started) * 1000),
            "discovery_duration_ms": discovery_duration_ms,
            "evidence_duration_ms": evidence_ms,
            "avg_page_duration_ms": _mean(page_durations),
            "p50_page_duration_ms": _percentile(page_durations, 50),
            "p95_page_duration_ms": _percentile(page_durations, 95),
            "agent_execution_duration_ms": agent_ms,
            "slowest_agents": _slowest_agents(results),
            "cache_hits": hits,
            "cache_misses": misses,
            "http_requests": misses,
            "pages_completed": len(usable),
            "pages_failed": pages_failed,
        }
        finish_batch_on_run(run, timing, self._repository)
        payload = {
            "batch_index": batch_index,
            "page_urls": [page.url for page in pages],
            "findings": [finding_to_record(item) for item in aggregated.findings],
            "limitations": all_limitations,
            "agent_failures": list(aggregated.agent_failures),
            "timing": timing,
            "page_results": [
                {"page_url": url, "has_dom": bool(ref.dom_summary.strip())}
                for url, ref in evidence_by_url.items()
            ],
        }
        state = "FAILED" if not usable else "COMPLETED"
        return BatchExecutionResult(
            state=state,
            findings=list(aggregated.findings),
            limitations=all_limitations,
            agent_failures=list(aggregated.agent_failures),
            pages_completed=len(usable),
            pages_failed=pages_failed,
            usable=usable,
            timing=timing,
            payload=payload,
        )

    async def collect_evidence(
        self,
        tenant_id: str,
        run_id: str,
        run: AnalysisRun,
        pages: Sequence[PageTarget],
        deadline_at: datetime,
    ) -> tuple[Dict[str, PageEvidenceRef], List[float], List[str], int]:
        """Capture pages concurrently with isolated contexts and per-page isolation."""
        evidence_by_url: Dict[str, PageEvidenceRef] = {}
        limitations: List[str] = []
        page_durations: List[float] = []
        pages_failed = 0
        lock = asyncio.Lock()
        base_scanned = run.coverage.pages_scanned

        async def _one(page: PageTarget) -> None:
            nonlocal pages_failed
            if datetime.now(timezone.utc) >= deadline_at:
                async with lock:
                    if "RUN_TIMEOUT" not in limitations:
                        limitations.append("RUN_TIMEOUT")
                return
            started = time.perf_counter()
            try:
                layout_metrics_enabled = (
                    AgentKind.HEURISTICS in run.preferences.enabled_agents
                )
                captured = await self._browser_evidence_collector.collect(
                    tenant_id=tenant_id,
                    run_id=run_id,
                    page_url=page.url,
                    device_profile=run.preferences.device_profile,
                    capture_screenshot=self._capture_screenshots,
                    deadline_at=deadline_at,
                    run_accessibility=(
                        AgentKind.ACCESSIBILITY in run.preferences.enabled_agents
                    ),
                    collect_layout_metrics=layout_metrics_enabled,
                )
            except ValidationError as exc:
                async with lock:
                    pages_failed += 1
                    limitations.append(f"BROWSER_EVIDENCE_GAP:{page.url}")
                    limitations.append(str(exc))
                payload = {
                    "tenant_id": tenant_id,
                    "scan_run_id": run_id,
                    "page_url": page.url,
                    "code": str(exc),
                }
                cause = exc.__cause__
                if hasattr(cause, "to_log_context"):
                    payload.update(dict(cause.to_log_context()))
                self._logger.error(
                    "browser_evidence.collection_failed",
                    payload,
                )
                return
            duration_ms = (time.perf_counter() - started) * 1000
            async with lock:
                layout_primary = (
                    layout_metrics_from_json(captured.layout_metrics_json)
                    if captured.layout_metrics_json
                    else None
                )
                layout_companion = (
                    layout_metrics_from_json(captured.companion_layout_metrics_json)
                    if captured.companion_layout_metrics_json
                    else None
                )
                evidence_by_url[page.url] = PageEvidenceRef(
                    page_url=page.url,
                    dom_summary=captured.dom_summary,
                    console_events=captured.console_events,
                    network_events=captured.network_events,
                    discovered_links=captured.discovered_links,
                    screenshot_ref=captured.screenshot_ref,
                    malformed_links=captured.malformed_links,
                    accessibility=captured.accessibility,
                    layout_metrics=layout_primary,
                    companion_layout_metrics=layout_companion,
                    companion_screenshot_ref=captured.companion_screenshot_ref,
                )
                limitations.extend(captured.limitations)
                if "SCREENSHOT_BUDGET_EXHAUSTED" in captured.limitations:
                    self._metrics.increment(
                        "budget.exhausted",
                        dimensions={
                            "tenant_id": tenant_id,
                            "scan_run_id": run_id,
                            "resource": "screenshots",
                        },
                    )
                elif self._capture_screenshots and captured.screenshot_ref is None:
                    limitations.append("SCREENSHOT_GAP")
                if layout_metrics_enabled and captured.layout_metrics_json is None:
                    limitations.append("LAYOUT_METRICS_GAP")
                page_durations.append(duration_ms)
                run.coverage = CoverageStats(
                    pages_discovered=run.coverage.pages_discovered,
                    pages_eligible=run.coverage.pages_eligible,
                    pages_planned=run.coverage.pages_planned,
                    pages_scanned=base_scanned + len(evidence_by_url),
                )
                self._repository.save_run(run)

        await run_bounded_until_failure(
            pages,
            _one,
            self._max_parallel_pages,
            self._logger,
            {"tenant_id": tenant_id, "scan_run_id": run_id},
        )
        return evidence_by_url, page_durations, limitations, pages_failed

    async def close_browser(self, run_id: str) -> None:
        """Release the run-scoped Chromium session."""
        closer = getattr(self._browser_evidence_collector, "close_run", None)
        if closer is None:
            return
        result = closer(run_id)
        if inspect.isawaitable(result):
            await result


def _mean(values: Sequence[float]) -> float:
    """Return the arithmetic mean or zero."""
    if not values:
        return 0.0
    return float(sum(values) / len(values))


def _percentile(values: Sequence[float], pct: float) -> float:
    """Linear interpolation percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return float(ordered[low] * (1.0 - weight) + ordered[high] * weight)


def _slowest_agents(results: Sequence) -> list:
    """Return top agents by p95 duration."""
    buckets: Dict[str, List[float]] = {}
    for result in results:
        duration = (result.finished_at - result.started_at).total_seconds() * 1000
        buckets.setdefault(result.agent_name.value, []).append(duration)
    ranked = sorted(
        (
            {
                "agent_name": name,
                "p95_ms": _percentile(times, 95),
                "avg_ms": _mean(times),
            }
            for name, times in buckets.items()
        ),
        key=lambda item: float(item["p95_ms"]),
        reverse=True,
    )
    return ranked[:5]
