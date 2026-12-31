"""Parallel evidence collection and screenshot-flag tests."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from unittest.mock import Mock

import pytest

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.orchestration.finding_aggregation import FindingAggregationService
from application.use_cases.process_inspection_batch import ProcessInspectionBatch
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import RunState
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from ports.outbound.results import BrowserEvidenceResult
from tests.support.recording_logger import RecordingLogger


class FakeRepo:
    def __init__(self, run: AnalysisRun) -> None:
        self.run = run

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        return self.run

    def save_run(self, run: AnalysisRun) -> None:
        self.run = run


class SlowCollector:
    def __init__(self, delay_s: float, fail_url: str = "") -> None:
        self.delay_s = delay_s
        self.fail_url = fail_url
        self.in_flight = 0
        self.max_in_flight = 0
        self.screenshot_flags: List[bool] = []

    async def collect(self, **kwargs):
        url = kwargs["page_url"]
        self.screenshot_flags.append(bool(kwargs.get("capture_screenshot")))
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delay_s)
            if url == self.fail_url:
                raise ValidationError("PAGE_FAILED")
            return BrowserEvidenceResult(page_url=url, dom_summary="<html></html>")
        finally:
            self.in_flight -= 1


def _make_run(count: int) -> AnalysisRun:
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(count, 0),
        state=RunState.RUNNING,
    )
    run.pages = [
        PageTarget(url=f"https://example.com/{index}", depth=0) for index in range(count)
    ]
    run.coverage = CoverageStats(
        pages_discovered=count,
        pages_eligible=count,
        pages_planned=count,
    )
    return run


def test_parallel_two_is_faster_than_sequential_on_fake_browser() -> None:
    """Wall-clock evidence duration must drop at MAX_PARALLEL_PAGES_PER_RUN=2."""
    pages = _make_run(4).pages
    deadline = datetime.now(timezone.utc) + timedelta(seconds=30)

    async def _timed(parallel: int) -> tuple[float, int]:
        collector = SlowCollector(0.12)
        run = _make_run(4)
        worker = ProcessInspectionBatch(
            repository=FakeRepo(run),
            browser_evidence_collector=collector,
            agent_execution_coordinator=Mock(),
            finding_aggregation=FindingAggregationService(),
            logger=RecordingLogger(),
            metrics=InMemoryMetricsAdapter("test"),
            run_timeout_seconds=30,
            max_parallel_pages=parallel,
            capture_screenshots=False,
        )
        started = time.perf_counter()
        await worker.collect_evidence(
            "tenant-a",
            run.run_id,
            run,
            pages,
            deadline,
        )
        return time.perf_counter() - started, collector.max_in_flight

    sequential_s, sequential_flight = asyncio.run(_timed(1))
    parallel_s, parallel_flight = asyncio.run(_timed(2))
    assert sequential_flight == 1
    assert parallel_flight == 2
    assert parallel_s < sequential_s * 0.8


def test_one_page_failure_does_not_cancel_sibling() -> None:
    """Per-page isolation keeps the successful sibling."""
    collector = SlowCollector(0.01, fail_url="https://example.com/0")
    run = _make_run(2)
    worker = ProcessInspectionBatch(
        repository=FakeRepo(run),
        browser_evidence_collector=collector,
        agent_execution_coordinator=Mock(),
        finding_aggregation=FindingAggregationService(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=30,
        max_parallel_pages=2,
        capture_screenshots=False,
    )
    evidence, _, limitations, failed = asyncio.run(
        worker.collect_evidence(
            "tenant-a",
            run.run_id,
            run,
            run.pages,
            datetime.now(timezone.utc) + timedelta(seconds=30),
        )
    )
    assert failed == 1
    assert "https://example.com/1" in evidence
    assert "https://example.com/0" not in evidence
    assert any("BROWSER_EVIDENCE_GAP" in item for item in limitations)


def test_screenshot_flag_is_passed_to_collector() -> None:
    """CAPTURE_SCREENSHOTS=false skips requesting a PNG."""
    collector = SlowCollector(0.0)
    run = _make_run(1)
    worker = ProcessInspectionBatch(
        repository=FakeRepo(run),
        browser_evidence_collector=collector,
        agent_execution_coordinator=Mock(),
        finding_aggregation=FindingAggregationService(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=30,
        max_parallel_pages=1,
        capture_screenshots=False,
    )
    asyncio.run(
        worker.collect_evidence(
            "tenant-a",
            run.run_id,
            run,
            run.pages,
            datetime.now(timezone.utc) + timedelta(seconds=30),
        )
    )
    assert collector.screenshot_flags == [False]


class ConflictingRepo(FakeRepo):
    """A second worker on the same run makes this worker's saves conflict."""

    def save_run(self, run: AnalysisRun) -> None:
        raise ValidationError("run version conflict")


class UnevenCollector(SlowCollector):
    """First page finishes early so its sibling is still capturing."""

    def __init__(self) -> None:
        super().__init__(0.0)
        self.started: List[str] = []

    async def collect(self, **kwargs):
        url = kwargs["page_url"]
        self.started.append(url)
        self.delay_s = 0.01 if url.endswith("/0") else 0.1
        return await super().collect(**kwargs)


def test_failed_page_task_settles_siblings_before_raising() -> None:
    """The caller closes the browser next, so no capture may outlive the failure."""
    collector = UnevenCollector()
    run = _make_run(6)
    worker = ProcessInspectionBatch(
        repository=ConflictingRepo(run),
        browser_evidence_collector=collector,
        agent_execution_coordinator=Mock(),
        finding_aggregation=FindingAggregationService(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=30,
        max_parallel_pages=2,
        capture_screenshots=False,
    )

    async def _scenario() -> None:
        with pytest.raises(ValidationError, match="run version conflict"):
            await worker.collect_evidence(
                "tenant-a",
                run.run_id,
                run,
                run.pages,
                datetime.now(timezone.utc) + timedelta(seconds=30),
            )
        assert collector.in_flight == 0
        await asyncio.sleep(0.3)
        assert len(collector.started) == 2

    asyncio.run(_scenario())
