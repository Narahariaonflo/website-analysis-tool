"""Run-timeout and batch orchestration tests."""

from __future__ import annotations

from typing import Optional
from unittest.mock import Mock

import pytest

from adapters.outbound.filesystem.report_renderer import SimpleReportRenderer
from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.orchestration.finding_aggregation import FindingAggregationService
from application.services.assistive_narrative import AssistiveNarrativeService
from application.use_cases.aggregate_inspection_batches import AggregateInspectionBatches
from application.use_cases.process_analysis_run import ProcessAnalysisRun
from application.use_cases.process_inspection_batch import BatchExecutionResult
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.value_objects.enums import AgentKind, RunState
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.support.recording_logger import RecordingLogger


class FakeRepo:
    def __init__(self, run: AnalysisRun) -> None:
        self.run = run

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        if self.run.tenant_id == tenant_id and self.run.run_id == run_id:
            return self.run
        return None

    def save_run(self, run: AnalysisRun) -> None:
        self.run = run


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def save_bytes(self, relative_path: str, content: bytes) -> str:
        self.objects[relative_path] = content
        return f"mem://{relative_path}"

    def save_text(self, relative_path: str, content: str) -> str:
        return self.save_bytes(relative_path, content.encode("utf-8"))

    def read_reference(self, storage_ref: str) -> bytes:
        return self.objects[storage_ref.replace("mem://", "", 1)]


def _failed_batch() -> BatchExecutionResult:
    return BatchExecutionResult(
        state="FAILED",
        findings=[],
        limitations=["RUN_TIMEOUT"],
        agent_failures=[],
        pages_completed=0,
        pages_failed=0,
        usable={},
        timing={"pages_completed": 0},
        payload={
            "batch_index": 1,
            "page_urls": ["https://example.com/"],
            "findings": [],
            "limitations": ["RUN_TIMEOUT"],
            "agent_failures": [],
            "timing": {"pages_completed": 0},
            "page_results": [],
        },
    )


def _ok_batch() -> BatchExecutionResult:
    result = _failed_batch()
    result.state = "COMPLETED"
    result.limitations = ["RUN_TIMEOUT"]
    result.payload["limitations"] = ["RUN_TIMEOUT"]
    result.timing = {"pages_completed": 1}
    result.payload["timing"] = {"pages_completed": 1}
    return result


def _processor(repo: FakeRepo, batch: Mock) -> ProcessAnalysisRun:
    store = MemoryStore()
    aggregation = FindingAggregationService()
    return ProcessAnalysisRun(
        repository=repo,
        validate_analysis_run=Mock(),
        plan_analysis_run=Mock(),
        process_inspection_batch=batch,
        aggregate_inspection_batches=AggregateInspectionBatches(
            artifact_store=store,
            finding_aggregation=aggregation,
            narrative=AssistiveNarrativeService(),
        ),
        publish_run_report=Mock(),
        artifact_store=store,
        report_renderer=SimpleReportRenderer(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=1,
        website_run_timeout_seconds=3600,
        page_analysis_batch_size=20,
    )


def test_run_timeout_fails_when_no_evidence_was_collected() -> None:
    """Expired batch budget without DOM evidence is FAILED with RUN_TIMEOUT."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        state=RunState.RUNNING,
    )
    run.pages = [PageTarget(url="https://example.com/", depth=0)]
    repo = FakeRepo(run)
    batch = Mock()

    async def execute(*args, **kwargs):
        return _failed_batch()

    async def close_run(*args, **kwargs):
        return None

    batch.execute = execute
    batch.close_browser = close_run
    _processor(repo, batch).execute("tenant-a", run.run_id)
    assert repo.run.state is RunState.FAILED
    assert repo.run.failure_reason == "timeout during the analysis"
    assert "RUN_TIMEOUT" in repo.run.summary.get("limitations", [])


def test_run_timeout_publishes_when_evidence_exists() -> None:
    """Deadline with captured evidence still aggregates and publishes."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(
            1,
            0,
            enabled_agents=frozenset({AgentKind.SEO}),
        ),
        state=RunState.RUNNING,
    )
    run.pages = [PageTarget(url="https://example.com/", depth=0)]
    run.coverage = CoverageStats(
        pages_discovered=1,
        pages_eligible=1,
        pages_planned=1,
        pages_scanned=0,
    )
    repo = FakeRepo(run)
    batch = Mock()

    async def execute(*args, **kwargs):
        return _ok_batch()

    async def close_run(*args, **kwargs):
        return None

    batch.execute = execute
    batch.close_browser = close_run
    processor = _processor(repo, batch)
    processor.execute("tenant-a", run.run_id)
    assert repo.run.state is RunState.AGGREGATING
    assert repo.run.failure_reason == "timeout during the analysis"
    assert "RUN_TIMEOUT" in repo.run.summary.get("limitations", [])
    processor._publish.execute.assert_called_once()


def test_resume_skips_completed_inspection_batch() -> None:
    """A completed batch is not replayed when the worker resumes."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(2, 0, enabled_agents=frozenset({AgentKind.SEO})),
        state=RunState.RUNNING,
    )
    run.pages = [
        PageTarget(url="https://example.com/a", depth=0),
        PageTarget(url="https://example.com/b", depth=0),
    ]
    run.coverage = CoverageStats(
        pages_discovered=2,
        pages_eligible=2,
        pages_planned=2,
        pages_scanned=1,
    )
    store = MemoryStore()
    first_key = "tenant-a/" + run.run_id + "/batch-1-attempt-1.json"
    store.save_bytes(
        first_key,
        b'{"batch_index":1,"page_urls":["https://example.com/a"],"findings":[],'
        b'"limitations":[],"agent_failures":[],"timing":{"pages_completed":1},'
        b'"page_results":[]}',
    )
    run.summary = {
        "inspection_batches": [
            {
                "batch_index": 1,
                "page_urls": ["https://example.com/a"],
                "state": "COMPLETED",
                "storage_ref": f"mem://{first_key}",
                "checksum": "x",
                "attempt": 1,
                "limitations": [],
                "timing": {"pages_completed": 1},
            },
            {
                "batch_index": 2,
                "page_urls": ["https://example.com/b"],
                "state": "PENDING",
                "storage_ref": None,
                "checksum": "",
                "attempt": 0,
                "limitations": [],
                "timing": {},
            },
        ],
        "batches_total": 2,
        "batches_completed": 1,
        "current_batch": 2,
    }
    repo = FakeRepo(run)
    seen: list[int] = []
    batch = Mock()

    async def execute(*args, **kwargs):
        seen.append(int(args[4]))
        return _ok_batch()

    async def close_run(*args, **kwargs):
        return None

    batch.execute = execute
    batch.close_browser = close_run
    aggregation = FindingAggregationService()
    processor = ProcessAnalysisRun(
        repository=repo,
        validate_analysis_run=Mock(),
        plan_analysis_run=Mock(),
        process_inspection_batch=batch,
        aggregate_inspection_batches=AggregateInspectionBatches(
            artifact_store=store,
            finding_aggregation=aggregation,
            narrative=AssistiveNarrativeService(),
        ),
        publish_run_report=Mock(),
        artifact_store=store,
        report_renderer=SimpleReportRenderer(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=1,
        website_run_timeout_seconds=3600,
        page_analysis_batch_size=1,
    )
    processor.execute("tenant-a", run.run_id)
    assert seen == [2]
    assert first_key in store.objects


def test_chromium_closes_once_after_all_inspection_batches() -> None:
    """Batch boundaries persist work; Chromium stays open until the run ends."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(2, 0, enabled_agents=frozenset({AgentKind.SEO})),
        state=RunState.RUNNING,
    )
    run.pages = [
        PageTarget(url="https://example.com/a", depth=0),
        PageTarget(url="https://example.com/b", depth=0),
    ]
    run.coverage = CoverageStats(
        pages_discovered=2,
        pages_eligible=2,
        pages_planned=2,
        pages_scanned=0,
    )
    repo = FakeRepo(run)
    closes = {"count": 0}
    batch = Mock()

    async def execute(*args, **kwargs):
        return _ok_batch()

    async def close_run(*args, **kwargs):
        closes["count"] += 1

    batch.execute = execute
    batch.close_browser = close_run
    processor = _processor(repo, batch)
    processor._page_analysis_batch_size = 1
    processor.execute("tenant-a", run.run_id)
    assert closes["count"] == 1



def _two_page_run() -> AnalysisRun:
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(2, 0, enabled_agents=frozenset({AgentKind.SEO})),
        state=RunState.RUNNING,
    )
    run.pages = [
        PageTarget(url="https://example.com/a", depth=0),
        PageTarget(url="https://example.com/b", depth=0),
    ]
    run.coverage = CoverageStats(
        pages_discovered=2,
        pages_eligible=2,
        pages_planned=2,
        pages_scanned=0,
    )
    return run


def test_each_batch_logs_start_and_finish() -> None:
    """Per-batch start/finish logs expose progress and duration for stall analysis."""
    repo = FakeRepo(_two_page_run())
    batch = Mock()

    async def execute(*args, **kwargs):
        return _ok_batch()

    async def close_run(*args, **kwargs):
        return None

    batch.execute = execute
    batch.close_browser = close_run
    processor = _processor(repo, batch)
    processor._page_analysis_batch_size = 1
    processor.execute("tenant-a", repo.run.run_id)
    started = processor._logger.events_named("analysis_run.batch_started")
    finished = processor._logger.events_named("analysis_run.batch_finished")
    assert [item["batch_index"] for item in started] == [1, 2]
    assert [item["batch_index"] for item in finished] == [1, 2]
    assert all(item["pages_in_batch"] == 1 for item in started)
    assert all(item["state"] == "COMPLETED" and "duration_ms" in item for item in finished)


def test_interrupted_batch_logs_and_still_closes_browser() -> None:
    """An interrupted batch is logged, re-raised, and the run-level browser close still runs."""
    repo = FakeRepo(_two_page_run())
    closes = {"count": 0}
    batch = Mock()

    async def execute(*args, **kwargs):
        raise RuntimeError("worker interrupted")

    async def close_run(*args, **kwargs):
        closes["count"] += 1

    batch.execute = execute
    batch.close_browser = close_run
    processor = _processor(repo, batch)
    with pytest.raises(RuntimeError, match="worker interrupted"):
        processor.execute("tenant-a", repo.run.run_id)
    interrupted = processor._logger.events_named("analysis_run.batch_interrupted")
    assert len(interrupted) == 1 and interrupted[0]["cause_type"] == "RuntimeError"
    assert not processor._logger.events_named("analysis_run.batch_finished")
    assert closes["count"] == 1
