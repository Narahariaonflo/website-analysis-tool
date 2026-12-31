"""Live cumulative agent-task progress, not pages_scanned × agents."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from unittest.mock import Mock

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.agents.contracts import AgentResult, AgentTask, PageEvidenceRef
from application.orchestration.agent_execution_coordinator import (
    AgentExecutionCoordinator,
)
from application.orchestration.agent_task_progress import (
    PROGRESS_KEY,
    AgentTaskProgress,
    from_completed_batches,
    progress_for_status,
    start_batch_on_run,
)
from application.orchestration.finding_aggregation import FindingAggregationService
from application.use_cases.get_run_status import GetRunStatus
from application.use_cases.process_inspection_batch import ProcessInspectionBatch
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.entities.inspection_batch import COMPLETED, InspectionBatch
from domain.value_objects.enums import AgentKind, AgentTaskStatus, RunState
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from ports.outbound.results import BrowserEvidenceResult
from tests.support.recording_logger import RecordingLogger

_TWO_AGENTS = frozenset({AgentKind.SEO, AgentKind.CONSOLE})


class FakeRepo:
    def __init__(self, run: AnalysisRun) -> None:
        self.run = run
        self.snapshots: List[dict] = []

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        return self.run

    def save_run(self, run: AnalysisRun) -> None:
        self.run = run
        payload = run.summary.get(PROGRESS_KEY)
        if payload:
            self.snapshots.append(dict(payload))


def _ok(task: AgentTask) -> AgentResult:
    return AgentResult(
        task_id=task.task_id,
        run_id=task.run_id,
        agent_name=task.agent_name,
        page_url=task.page_target.url,
        status=AgentTaskStatus.SUCCEEDED,
    )


def _run(page_count: int, agents: frozenset = _TWO_AGENTS) -> AnalysisRun:
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(
            max_pages=page_count,
            max_depth=1,
            enabled_agents=agents,
        ),
        state=RunState.RUNNING,
    )
    run.pages = [
        PageTarget(url=f"https://example.com/{index}", depth=0)
        for index in range(page_count)
    ]
    run.coverage = CoverageStats(
        pages_discovered=page_count,
        pages_eligible=page_count,
        pages_planned=page_count,
    )
    return run


def test_record_increments_as_individual_tasks_finish() -> None:
    """Each terminal task bumps site and current-batch counters immediately."""
    progress = AgentTaskProgress(planned=8)
    progress.begin_batch(4)
    progress.record(AgentTaskStatus.SUCCEEDED)
    progress.record(AgentTaskStatus.SUCCEEDED)
    assert progress.completed == 2
    assert progress.current_batch_completed == 2
    assert progress.planned == 8


def test_completed_batch_counts_remain_when_opening_next_batch() -> None:
    """Batch 2 must not reset overall completed back to 0."""
    run = _run(4)
    run.summary = {
        "current_batch": 2,
        "inspection_batches": [
            InspectionBatch(
                batch_index=1,
                page_urls=(run.pages[0].url, run.pages[1].url),
                state=COMPLETED,
                timing={
                    "agent_tasks_completed": 4,
                    "agent_tasks_failed": 0,
                    "agent_tasks_skipped": 0,
                },
            ).to_record(),
            InspectionBatch(
                batch_index=2,
                page_urls=(run.pages[2].url, run.pages[3].url),
                state="RUNNING",
            ).to_record(),
        ],
    }
    progress = start_batch_on_run(run, 2)
    assert progress.completed == 4
    assert progress.planned == 8
    assert progress.current_batch_planned == 4
    assert progress.current_batch_completed == 0
    progress.record(AgentTaskStatus.SUCCEEDED)
    assert progress.completed == 5
    assert progress.current_batch_completed == 1


def test_failed_and_skipped_tasks_are_counted() -> None:
    """Failed and skipped terminals are first-class counters."""
    progress = AgentTaskProgress(planned=8)
    progress.begin_batch(4)
    progress.record(AgentTaskStatus.SUCCEEDED)
    progress.record(AgentTaskStatus.FAILED)
    progress.record(AgentTaskStatus.SKIPPED)
    assert progress.completed == 1
    assert progress.failed == 1
    assert progress.skipped == 1
    assert progress.current_batch_failed == 1
    assert progress.current_batch_skipped == 1
    progress.account_unstarted()
    assert progress.current_batch_skipped == 2
    assert progress.skipped == 2
    assert progress.completed + progress.failed + progress.skipped == 4


def test_counters_never_exceed_planned() -> None:
    """Clamp rejects extra terminals past the site and batch ceilings."""
    progress = AgentTaskProgress(planned=2)
    progress.begin_batch(2)
    for _ in range(10):
        progress.record(AgentTaskStatus.SUCCEEDED)
    progress.account_unstarted()
    assert progress.completed == 2
    assert progress.failed == 0
    assert progress.skipped == 0
    assert progress.current_batch_completed == 2
    assert progress.completed <= progress.planned
    assert progress.current_batch_completed <= progress.current_batch_planned


def test_resume_reconstructs_progress_from_completed_batch_timing() -> None:
    """Worker restart without live summary still rebuilds from batch artifacts."""
    run = _run(4)
    run.summary = {
        "current_batch": 2,
        "batches_total": 2,
        "batches_completed": 1,
        "inspection_batches": [
            {
                "batch_index": 1,
                "page_urls": [run.pages[0].url, run.pages[1].url],
                "state": COMPLETED,
                "timing": {
                    "agent_tasks_completed": 3,
                    "agent_tasks_failed": 1,
                    "agent_tasks_skipped": 0,
                },
            },
            {
                "batch_index": 2,
                "page_urls": [run.pages[2].url, run.pages[3].url],
                "state": "PENDING",
                "timing": {},
            },
        ],
    }
    run.coverage = CoverageStats(
        pages_discovered=4,
        pages_eligible=4,
        pages_planned=4,
        pages_scanned=4,
    )
    rebuilt = from_completed_batches(
        [
            InspectionBatch.from_record(item)
            for item in run.summary["inspection_batches"]
        ],
        planned=8,
        agents=2,
    )
    assert rebuilt.completed == 3
    assert rebuilt.failed == 1
    assert rebuilt.skipped == 0
    status = GetRunStatus(FakeRepo(run), RecordingLogger()).execute(
        "tenant-a",
        run.run_id,
    )
    assert status.progress.agent_tasks_planned == 8
    assert status.progress.agent_tasks_completed == 3
    assert status.progress.agent_tasks_failed == 1
    assert status.progress.current_batch_agent_tasks_planned == 4
    assert status.progress.current_batch_agent_tasks_completed == 0
    assert status.progress.agent_tasks_completed != (
        run.coverage.pages_scanned * len(run.preferences.enabled_agents)
    )


def test_get_run_status_exposes_site_and_current_batch_fields() -> None:
    """Status reports 296/800 overall and 136/160 current-batch style fields."""
    run = _run(100, frozenset(AgentKind))
    run.summary = {
        PROGRESS_KEY: {
            "planned": 800,
            "completed": 296,
            "failed": 0,
            "skipped": 0,
            "current_batch_planned": 160,
            "current_batch_completed": 136,
            "current_batch_failed": 0,
            "current_batch_skipped": 0,
        },
        "current_batch": 2,
        "batches_total": 5,
        "batches_completed": 1,
    }
    status = GetRunStatus(FakeRepo(run), RecordingLogger()).execute(
        "tenant-a",
        run.run_id,
    )
    assert status.progress.agent_tasks_planned == 100 * len(AgentKind)
    assert status.progress.agent_tasks_completed == 296
    assert status.progress.current_batch_agent_tasks_planned == 160
    assert status.progress.current_batch_agent_tasks_completed == 136


def test_coordinator_notifies_after_each_terminal_including_skips() -> None:
    """Progress callback fires per task, including deadline skips."""
    seen: List[AgentTaskStatus] = []
    coordinator = AgentExecutionCoordinator(
        agents={AgentKind.SEO: _ok, AgentKind.CONSOLE: _ok},
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        max_in_flight=1,
    )
    preferences = ScanPreferences(
        max_pages=1,
        max_depth=0,
        enabled_agents=_TWO_AGENTS,
    )
    asyncio.run(
        coordinator.execute(
            tenant_id="tenant-a",
            run_id="run-a",
            pages=[PageTarget(url="https://example.com/", depth=0)],
            preferences=preferences,
            evidence_by_url={},
            deadline_at=datetime.now(timezone.utc) - timedelta(seconds=1),
            on_task_finished=lambda result: seen.append(result.status),
        ),
    )
    assert seen == [AgentTaskStatus.SKIPPED, AgentTaskStatus.SKIPPED]


def test_process_inspection_batch_persists_progress_before_batch_ends() -> None:
    """save_run snapshots must climb as tasks finish, not only at batch close."""
    run = _run(2)
    run.summary = {
        "current_batch": 1,
        "inspection_batches": [
            InspectionBatch(
                batch_index=1,
                page_urls=(run.pages[0].url, run.pages[1].url),
            ).to_record(),
        ],
    }
    repo = FakeRepo(run)
    coordinator = AgentExecutionCoordinator(
        agents={AgentKind.SEO: _ok, AgentKind.CONSOLE: _ok},
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        max_in_flight=1,
    )
    processor = ProcessInspectionBatch(
        repository=repo,
        browser_evidence_collector=Mock(),
        agent_execution_coordinator=coordinator,
        finding_aggregation=FindingAggregationService(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=30,
        max_parallel_pages=2,
        capture_screenshots=False,
    )

    async def _collect(**kwargs):
        return BrowserEvidenceResult(
            page_url=kwargs["page_url"],
            dom_summary="<html></html>",
        )

    processor._browser_evidence_collector.collect = _collect
    deadline = datetime.now(timezone.utc) + timedelta(seconds=30)
    outcome = asyncio.run(
        processor.execute(
            "tenant-a",
            run.run_id,
            run,
            run.pages,
            1,
            0,
            deadline,
        ),
    )
    completed_live = [item["completed"] for item in repo.snapshots]
    assert 1 in completed_live
    assert 2 in completed_live
    assert 3 in completed_live
    assert completed_live[-1] == 4
    assert outcome.timing["agent_tasks_completed"] == 4
    assert outcome.timing["agent_tasks_failed"] == 0
    live = progress_for_status(repo.run)
    assert live.completed == 4
    assert live.planned == 4
    assert live.current_batch_completed == 4
