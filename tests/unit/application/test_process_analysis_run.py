"""Run-timeout orchestration tests."""

from __future__ import annotations

from typing import Optional
from unittest.mock import Mock

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.agents.contracts import AgentResult, PageEvidenceRef
from application.orchestration.finding_aggregation import FindingAggregationService
from application.services.assistive_narrative import AssistiveNarrativeService
from application.use_cases.process_analysis_run import ProcessAnalysisRun
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.value_objects.enums import AgentKind, AgentTaskStatus, RunState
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


def test_run_timeout_fails_when_no_evidence_was_collected() -> None:
    """Expired run budget without DOM evidence is FAILED with RUN_TIMEOUT."""
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        state=RunState.RUNNING,
    )
    run.pages = [PageTarget(url="https://example.com/", depth=0)]
    repo = FakeRepo(run)
    processor = ProcessAnalysisRun(
        repository=repo,
        validate_analysis_run=Mock(),
        plan_analysis_run=Mock(),
        browser_evidence_collector=Mock(),
        agent_execution_coordinator=Mock(),
        finding_aggregation=FindingAggregationService(),
        assistive_narrative=AssistiveNarrativeService(),
        publish_run_report=Mock(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=1,
    )
    processor._deadline_passed = lambda started: True  # noqa: ARG005
    processor.execute("tenant-a", run.run_id)
    assert repo.run.state is RunState.FAILED
    assert repo.run.failure_reason == "timeout during the analysis"
    assert "RUN_TIMEOUT" in repo.run.summary.get("limitations", [])


def test_run_timeout_publishes_when_evidence_exists() -> None:
    """Deadline during agents still aggregates captured evidence and publishes."""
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
    processor = ProcessAnalysisRun(
        repository=repo,
        validate_analysis_run=Mock(),
        plan_analysis_run=Mock(),
        browser_evidence_collector=Mock(),
        agent_execution_coordinator=Mock(),
        finding_aggregation=FindingAggregationService(),
        assistive_narrative=AssistiveNarrativeService(),
        publish_run_report=Mock(),
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=1,
    )

    async def fake_collect(*args, **kwargs):
        return (
            {
                "https://example.com/": PageEvidenceRef(
                    page_url="https://example.com/",
                    dom_summary="<html></html>",
                ),
            },
            [],
        )

    async def fake_execute(**kwargs):
        task = AgentResult(
            task_id="task-1",
            run_id=run.run_id,
            agent_name=AgentKind.SEO,
            page_url="https://example.com/",
            status=AgentTaskStatus.SKIPPED,
            warnings=("RUN_TIMEOUT",),
        )
        return (task,)

    processor._collect_evidence = fake_collect  # type: ignore[method-assign]
    processor._coordinator.execute = fake_execute  # type: ignore[method-assign]
    processor.execute("tenant-a", run.run_id)
    assert repo.run.state is RunState.AGGREGATING
    assert repo.run.failure_reason == "timeout during the analysis"
    assert "RUN_TIMEOUT" in repo.run.summary.get("limitations", [])
