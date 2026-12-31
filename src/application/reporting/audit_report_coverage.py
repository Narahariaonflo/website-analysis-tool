"""Coverage phrasing helpers for audit report methodology."""

from __future__ import annotations

from typing import Optional


def agent_task_coverage_sentence(coverage: dict) -> Optional[str]:
    """Return agent-task progress text or None when counts were not recorded."""
    planned_raw = coverage.get("agent_tasks_planned")
    completed_raw = coverage.get("agent_tasks_completed")
    if planned_raw is None and completed_raw is None:
        return None
    planned = int(planned_raw or 0)
    completed = int(completed_raw or 0)
    if planned == 0 and completed == 0:
        return "Agent task counts were not recorded for this run."
    return f"Agent tasks completed: {completed} / {planned}."