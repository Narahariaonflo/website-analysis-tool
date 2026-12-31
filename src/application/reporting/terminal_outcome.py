"""Decide COMPLETED vs PARTIAL from material execution gaps only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from application.accessibility_limitations import (
    INFORMATIONAL_ACCESSIBILITY_LIMITATIONS,
    INFORMATIONAL_ACCESSIBILITY_PREFIXES,
)
from application.discovery.limitations import (
    INFORMATIONAL_DISCOVERY_LIMITATIONS,
    PLANNING_TIMEOUT,
    ROBOTS_TXT_DISALLOWS_SEED,
)
from application.performance_limitations import (
    INFORMATIONAL_PERFORMANCE_LIMITATIONS,
    INFORMATIONAL_PERFORMANCE_PREFIXES,
)
from application.orchestration.inspection_batch_store import load_batches
from domain.entities.analysis_run import AnalysisRun
from domain.entities.inspection_batch import COMPLETED, InspectionBatch
from domain.services.link_resolution import MALFORMED_LINKS_SKIPPED
from domain.value_objects.enums import RunState


INFORMATIONAL_LIMITATIONS = frozenset(
    {
        "PSI_DISABLED_BY_DEFAULT",
        "EXTERNAL_LINK_VALIDATION_DISABLED",
        "SCREENSHOT_BUDGET_EXHAUSTED",
        "SCREENSHOT_GAP",
        "MAX_PAGES_REACHED",
        "MAX_DEPTH_REACHED",
        MALFORMED_LINKS_SKIPPED,
    },
) | INFORMATIONAL_DISCOVERY_LIMITATIONS | INFORMATIONAL_ACCESSIBILITY_LIMITATIONS | INFORMATIONAL_PERFORMANCE_LIMITATIONS
TIMEOUT_LIMITATIONS = frozenset(
    {"RUN_TIMEOUT", "WEBSITE_RUN_TIMEOUT", PLANNING_TIMEOUT},
)
PARTIAL_REASON = "partial analysis due to agent or coverage limitations"
TIMEOUT_REASON = "timeout during the analysis"
ROBOTS_DISALLOWED_REASON = "robots.txt disallows the submitted URL"
NO_EVIDENCE_REASON = "no usable evidence after unrecoverable collection failure"


@dataclass(frozen=True)
class TerminalOutcome:
    """Decided report/run terminal state plus operator failure reason."""

    state: str
    failure_reason: Optional[str]


def decide_terminal_outcome(
    run: AnalysisRun,
    batches: Optional[Sequence[InspectionBatch]] = None,
) -> TerminalOutcome:
    """Return COMPLETED unless a material execution gap is present.

    ``pages_scanned < pages_planned`` is not a PARTIAL reason. Crawl ceilings
    and other informational limitations stay eligible for COMPLETED.
    """
    items = list(batches) if batches is not None else load_batches(run)
    limitations = [str(item) for item in run.summary.get("limitations", [])]
    pages_failed = sum(
        int((item.timing or {}).get("pages_failed") or 0) for item in items
    )
    incomplete_batches = any(item.state != COMPLETED for item in items)
    material_limitations = [
        item
        for item in limitations
        if item not in INFORMATIONAL_LIMITATIONS
        and not item.startswith(INFORMATIONAL_ACCESSIBILITY_PREFIXES)
        and not item.startswith(INFORMATIONAL_PERFORMANCE_PREFIXES)
    ]
    has_timeout = any(item in TIMEOUT_LIMITATIONS for item in limitations)
    has_gap = bool(
        run.summary.get("agent_failures")
        or material_limitations
        or incomplete_batches
        or pages_failed
    )
    if not has_gap:
        return TerminalOutcome(state=RunState.COMPLETED.value, failure_reason=None)
    reason = TIMEOUT_REASON if has_timeout else PARTIAL_REASON
    return TerminalOutcome(state=RunState.PARTIAL.value, failure_reason=reason)


def no_evidence_reason(limitations: Sequence[str], timed_out: bool) -> str:
    """Explain a run that failed without any completed batch."""
    if ROBOTS_TXT_DISALLOWS_SEED in limitations:
        return ROBOTS_DISALLOWED_REASON
    return TIMEOUT_REASON if timed_out else NO_EVIDENCE_REASON


def apply_terminal_outcome(
    run: AnalysisRun,
    batches: Optional[List[InspectionBatch]] = None,
) -> TerminalOutcome:
    """Write ``failure_reason`` and ``report_state`` from the shared rule."""
    outcome = decide_terminal_outcome(run, batches)
    run.failure_reason = outcome.failure_reason
    run.summary = {**run.summary, "report_state": outcome.state}
    return outcome
