"""Build scan coverage statistics for reports and previews."""

from __future__ import annotations

from typing import Any, Dict, List

from application.discovery.limitations import PLANNING_TIMEOUT
from application.orchestration.inspection_batch_store import load_batches
from application.reporting.terminal_outcome import (
    TIMEOUT_LIMITATIONS,
    decide_terminal_outcome,
)
from domain.entities.analysis_run import AnalysisRun
from domain.entities.inspection_batch import COMPLETED
from domain.value_objects.enums import RunState


def build_scan_coverage(run: AnalysisRun, batch_size: int) -> Dict[str, Any]:
    """Assemble planned/captured/batch/agent coverage from persisted run state."""
    batches = load_batches(run)
    batch_rows: List[Dict[str, int]] = []
    pages_failed = 0
    for batch in batches:
        timing = batch.timing or {}
        planned = len(batch.page_urls)
        completed = int(timing.get("pages_completed") or 0)
        pages_failed += int(timing.get("pages_failed") or 0)
        batch_rows.append(
            {
                "batch_index": batch.batch_index,
                "pages_completed": completed,
                "pages_planned": planned,
                "agent_tasks_completed": int(timing.get("agent_tasks_completed") or 0),
                "agent_tasks_failed": int(timing.get("agent_tasks_failed") or 0),
                "agent_tasks_skipped": int(timing.get("agent_tasks_skipped") or 0),
            },
        )
    progress = run.summary.get("agent_task_progress") or {}
    limitations = [str(item) for item in run.summary.get("limitations", [])]
    completed_batches = sum(1 for item in batches if item.state == COMPLETED)
    site = {
        "agent_tasks_planned": int(progress.get("planned") or 0),
        "agent_tasks_completed": int(progress.get("completed") or 0),
        "agent_tasks_failed": int(progress.get("failed") or 0),
        "agent_tasks_skipped": int(progress.get("skipped") or 0),
    }
    current_batch = {
        "agent_tasks_planned": int(progress.get("current_batch_planned") or 0),
        "agent_tasks_completed": int(progress.get("current_batch_completed") or 0),
        "agent_tasks_failed": int(progress.get("current_batch_failed") or 0),
        "agent_tasks_skipped": int(progress.get("current_batch_skipped") or 0),
    }
    return {
        "pages_planned": run.coverage.pages_planned,
        "pages_captured": run.coverage.pages_scanned,
        "pages_failed": pages_failed,
        "batches_completed": int(
            run.summary.get("batches_completed") or completed_batches,
        ),
        "batches_total": int(run.summary.get("batches_total") or len(batches)),
        "batch_size": int(batch_size),
        "batches": batch_rows,
        "agent_tasks_planned": site["agent_tasks_planned"],
        "agent_tasks_completed": site["agent_tasks_completed"],
        "agent_tasks_failed": site["agent_tasks_failed"],
        "agent_tasks_skipped": site["agent_tasks_skipped"],
        "site": site,
        "current_batch": current_batch,
        "limitations": limitations,
        "lighthouse_measured_urls": [
            str(item) for item in run.summary.get("lighthouse_measured_urls", [])
        ],
        "timeouts": {
            "batch": "RUN_TIMEOUT" in limitations,
            "website": "WEBSITE_RUN_TIMEOUT" in limitations,
            "planning": PLANNING_TIMEOUT in limitations,
            "any": any(item in TIMEOUT_LIMITATIONS for item in limitations),
        },
    }


def terminal_report_state(run: AnalysisRun) -> str:
    """State to print on a published report; never RENDERING."""
    stored = str(run.summary.get("report_state") or "")
    if stored in {
        RunState.COMPLETED.value,
        RunState.PARTIAL.value,
        RunState.FAILED.value,
    }:
        return stored
    if run.state in {RunState.COMPLETED, RunState.PARTIAL, RunState.FAILED}:
        return run.state.value
    return decide_terminal_outcome(run).state
