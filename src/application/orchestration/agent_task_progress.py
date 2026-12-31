"""Site-wide and current-batch agent-task counters from real task results."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from domain.entities.analysis_run import AnalysisRun
from domain.entities.inspection_batch import COMPLETED, InspectionBatch
from domain.value_objects.enums import AgentTaskStatus
from ports.outbound.repository import ScanRepositoryPort

PROGRESS_KEY = "agent_task_progress"


@dataclass
class AgentTaskProgress:
    """Cumulative agent-task counts; never derived from pages_scanned."""

    planned: int = 0
    completed: int = 0
    failed: int = 0
    skipped: int = 0
    current_batch_planned: int = 0
    current_batch_completed: int = 0
    current_batch_failed: int = 0
    current_batch_skipped: int = 0

    def begin_batch(self, batch_planned: int) -> None:
        """Reset current-batch counters without dropping completed-batch totals."""
        self.current_batch_planned = max(0, int(batch_planned))
        self.current_batch_completed = 0
        self.current_batch_failed = 0
        self.current_batch_skipped = 0

    def record(self, status: AgentTaskStatus) -> None:
        """Count one finished task if it still fits under planned ceilings."""
        if self._site_full() or self._current_full():
            return
        if status is AgentTaskStatus.SUCCEEDED:
            self.completed += 1
            self.current_batch_completed += 1
        elif status is AgentTaskStatus.FAILED:
            self.failed += 1
            self.current_batch_failed += 1
        elif status is AgentTaskStatus.SKIPPED:
            self.skipped += 1
            self.current_batch_skipped += 1
        self.clamp()

    def account_unstarted(self) -> None:
        """Count remaining current-batch slots as skipped (no evidence or unqueued)."""
        remainder = self.current_batch_planned - self._current_terminal()
        if remainder <= 0:
            return
        site_room = max(0, self.planned - self._site_terminal())
        add = min(remainder, site_room) if self.planned else remainder
        self.skipped += add
        self.current_batch_skipped += add
        self.clamp()

    def clamp(self) -> "AgentTaskProgress":
        """Ensure no counter exceeds its planned ceiling."""
        self.planned = max(0, self.planned)
        self.current_batch_planned = max(0, self.current_batch_planned)
        self.completed = min(max(0, self.completed), self.planned)
        self.failed = min(max(0, self.failed), max(0, self.planned - self.completed))
        self.skipped = min(
            max(0, self.skipped),
            max(0, self.planned - self.completed - self.failed),
        )
        cap = self.current_batch_planned
        self.current_batch_completed = min(max(0, self.current_batch_completed), cap)
        self.current_batch_failed = min(
            max(0, self.current_batch_failed),
            max(0, cap - self.current_batch_completed),
        )
        self.current_batch_skipped = min(
            max(0, self.current_batch_skipped),
            max(0, cap - self.current_batch_completed - self.current_batch_failed),
        )
        return self

    def to_dict(self) -> dict[str, int]:
        """Serialize for run.summary."""
        return {
            "planned": self.planned,
            "completed": self.completed,
            "failed": self.failed,
            "skipped": self.skipped,
            "current_batch_planned": self.current_batch_planned,
            "current_batch_completed": self.current_batch_completed,
            "current_batch_failed": self.current_batch_failed,
            "current_batch_skipped": self.current_batch_skipped,
        }

    def _site_terminal(self) -> int:
        return self.completed + self.failed + self.skipped

    def _current_terminal(self) -> int:
        return (
            self.current_batch_completed
            + self.current_batch_failed
            + self.current_batch_skipped
        )

    def _site_full(self) -> bool:
        return self.planned > 0 and self._site_terminal() >= self.planned

    def _current_full(self) -> bool:
        return (
            self.current_batch_planned > 0
            and self._current_terminal() >= self.current_batch_planned
        )

    @classmethod
    def from_mapping(cls, payload: Optional[Mapping[str, Any]]) -> "AgentTaskProgress":
        """Rebuild counters from persisted JSON."""
        data = payload or {}
        return cls(
            planned=_as_int(data.get("planned")),
            completed=_as_int(data.get("completed")),
            failed=_as_int(data.get("failed")),
            skipped=_as_int(data.get("skipped")),
            current_batch_planned=_as_int(data.get("current_batch_planned")),
            current_batch_completed=_as_int(data.get("current_batch_completed")),
            current_batch_failed=_as_int(data.get("current_batch_failed")),
            current_batch_skipped=_as_int(data.get("current_batch_skipped")),
        ).clamp()


def agent_count(run: AnalysisRun) -> int:
    """Number of enabled agents in the planned matrix."""
    return len(run.preferences.enabled_agents)


def site_planned(run: AnalysisRun) -> int:
    """Total agent tasks for every planned page on the run."""
    return len(run.pages) * agent_count(run)


def batch_planned(page_count: int, agents: int) -> int:
    """Agent tasks planned for one inspection batch."""
    return max(0, int(page_count)) * max(0, int(agents))


def from_completed_batches(
    batches: Sequence[InspectionBatch],
    planned: int,
    agents: int,
) -> AgentTaskProgress:
    """Rebuild site totals from COMPLETED batch timing only (resume-safe)."""
    del agents
    progress = AgentTaskProgress(planned=planned)
    for batch in batches:
        if batch.state != COMPLETED:
            continue
        timing = batch.timing or {}
        progress.completed += _as_int(timing.get("agent_tasks_completed"))
        progress.failed += _as_int(timing.get("agent_tasks_failed"))
        progress.skipped += _as_int(timing.get("agent_tasks_skipped"))
    return progress.clamp()


def persist_on_run(run: AnalysisRun, progress: AgentTaskProgress) -> None:
    """Write counters onto run.summary only (save_run must not touch lease columns)."""
    run.summary = {**run.summary, PROGRESS_KEY: progress.clamp().to_dict()}


def record_task_on_run(
    run: AnalysisRun,
    status: AgentTaskStatus,
    repository: ScanRepositoryPort,
) -> AgentTaskProgress:
    """Persist one terminal task immediately; does not wait for the batch."""
    progress = AgentTaskProgress.from_mapping(run.summary.get(PROGRESS_KEY))
    progress.planned = site_planned(run)
    progress.record(status)
    persist_on_run(run, progress)
    repository.save_run(run)
    return progress


def finish_batch_on_run(
    run: AnalysisRun,
    timing: dict[str, Any],
    repository: ScanRepositoryPort,
) -> AgentTaskProgress:
    """Mark unstarted current-batch slots skipped and copy counts into timing."""
    progress = AgentTaskProgress.from_mapping(run.summary.get(PROGRESS_KEY))
    progress.planned = site_planned(run)
    apply_batch_timing(progress, timing)
    persist_on_run(run, progress)
    repository.save_run(run)
    return progress


def start_batch_on_run(run: AnalysisRun, page_count: int) -> AgentTaskProgress:
    """Rebuild site totals from COMPLETED batches, then open this batch at zero."""
    planned = site_planned(run)
    agents = agent_count(run)
    batches = [
        InspectionBatch.from_record(item)
        for item in (run.summary.get("inspection_batches") or [])
        if isinstance(item, dict)
    ]
    progress = from_completed_batches(batches, planned, agents)
    progress.begin_batch(batch_planned(page_count, agents))
    persist_on_run(run, progress)
    return progress


def apply_batch_timing(progress: AgentTaskProgress, timing: dict[str, Any]) -> None:
    """Copy current-batch counters into batch artifact timing after account_unstarted."""
    progress.account_unstarted()
    progress.clamp()
    timing["agent_tasks_completed"] = progress.current_batch_completed
    timing["agent_tasks_failed"] = progress.current_batch_failed
    timing["agent_tasks_skipped"] = progress.current_batch_skipped


def progress_for_status(run: AnalysisRun) -> AgentTaskProgress:
    """Prefer live persisted counters; otherwise reconstruct from batch artifacts."""
    planned = site_planned(run)
    agents = agent_count(run)
    batches = [
        InspectionBatch.from_record(item)
        for item in (run.summary.get("inspection_batches") or [])
        if isinstance(item, dict)
    ]
    stored = AgentTaskProgress.from_mapping(run.summary.get(PROGRESS_KEY))
    current_index = _as_int(run.summary.get("current_batch"))
    current = next((item for item in batches if item.batch_index == current_index), None)
    current_planned = batch_planned(len(current.page_urls), agents) if current else 0
    if _has_live_counts(stored):
        stored.planned = planned
        if stored.current_batch_planned == 0:
            stored.current_batch_planned = current_planned
        return stored.clamp()
    rebuilt = from_completed_batches(batches, planned, agents)
    rebuilt.current_batch_planned = current_planned
    if current is not None:
        timing = current.timing or {}
        rebuilt.current_batch_completed = _as_int(timing.get("agent_tasks_completed"))
        rebuilt.current_batch_failed = _as_int(timing.get("agent_tasks_failed"))
        rebuilt.current_batch_skipped = _as_int(timing.get("agent_tasks_skipped"))
        if current.state != COMPLETED:
            rebuilt.completed += rebuilt.current_batch_completed
            rebuilt.failed += rebuilt.current_batch_failed
            rebuilt.skipped += rebuilt.current_batch_skipped
    return rebuilt.clamp()


def _has_live_counts(progress: AgentTaskProgress) -> bool:
    return bool(
        progress.planned
        or progress.completed
        or progress.failed
        or progress.skipped
        or progress.current_batch_planned
        or progress.current_batch_completed
        or progress.current_batch_failed
        or progress.current_batch_skipped
    )


def _as_int(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
