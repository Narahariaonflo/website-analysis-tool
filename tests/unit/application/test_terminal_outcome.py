"""COMPLETED vs PARTIAL uses material gaps, not scanned-vs-planned."""

from application.reporting.terminal_outcome import (
    PARTIAL_REASON,
    TIMEOUT_REASON,
    decide_terminal_outcome,
)
from domain.entities.analysis_run import AnalysisRun
from domain.entities.inspection_batch import InspectionBatch
from domain.value_objects.enums import RunState
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl


def _run(
    *,
    planned: int = 100,
    scanned: int = 100,
    limitations=(),
    agent_failures=(),
    batches=None,
) -> AnalysisRun:
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(planned, 0),
        state=RunState.AGGREGATING,
        coverage=CoverageStats(
            pages_discovered=planned + 20,
            pages_eligible=planned + 20,
            pages_planned=planned,
            pages_scanned=scanned,
        ),
        summary={
            "limitations": list(limitations),
            "agent_failures": list(agent_failures),
        },
    )
    if batches is None:
        batches = [
            InspectionBatch(
                batch_index=index,
                page_urls=tuple(f"https://example.com/{index}-{n}" for n in range(20)),
                state="COMPLETED",
                timing={"pages_completed": 20, "pages_failed": 0},
            )
            for index in range(1, 6)
        ]
    run.summary["inspection_batches"] = [item.to_record() for item in batches]
    return run, batches


def test_ceiling_and_full_capture_is_completed() -> None:
    """100/100 with MAX_PAGES_REACHED is COMPLETED."""
    run, batches = _run(limitations=("MAX_PAGES_REACHED",))
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.COMPLETED.value
    assert outcome.failure_reason is None


def test_scanned_below_planned_with_ceiling_is_completed() -> None:
    """pages_scanned < pages_planned is not PARTIAL when batches completed."""
    run, batches = _run(scanned=95, limitations=("MAX_PAGES_REACHED",))
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.COMPLETED.value
    assert outcome.failure_reason is None


def test_max_depth_or_psi_alone_is_completed() -> None:
    """Informational depth/PSI notes do not force PARTIAL."""
    for code in ("MAX_DEPTH_REACHED", "PSI_DISABLED_BY_DEFAULT"):
        run, batches = _run(limitations=(code,))
        outcome = decide_terminal_outcome(run, batches)
        assert outcome.state == RunState.COMPLETED.value, code


def test_capture_failures_are_partial() -> None:
    """pages_failed is a material execution gap."""
    batches = [
        InspectionBatch(
            batch_index=1,
            page_urls=("https://example.com/a",),
            state="COMPLETED",
            timing={"pages_completed": 0, "pages_failed": 1},
        ),
    ]
    run, _ = _run(planned=1, scanned=0, batches=batches)
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.PARTIAL.value
    assert outcome.failure_reason == PARTIAL_REASON


def test_incomplete_batch_is_partial() -> None:
    """A non-COMPLETED batch is a material gap."""
    batches = [
        InspectionBatch(
            batch_index=1,
            page_urls=("https://example.com/a",),
            state="FAILED",
            timing={"pages_completed": 0, "pages_failed": 0},
        ),
    ]
    run, _ = _run(planned=1, scanned=0, batches=batches)
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.PARTIAL.value


def test_agent_failure_is_partial() -> None:
    """Recorded agent failures force PARTIAL."""
    run, batches = _run(agent_failures=("seo:https://example.com/:AGENT_EXCEPTION",))
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.PARTIAL.value


def test_accessibility_automation_notice_is_completed() -> None:
    """Automated-only and manual-review accessibility notes are informational."""
    from application.accessibility_limitations import AUTOMATED_CHECKS_ONLY

    run, batches = _run(
        limitations=(
            AUTOMATED_CHECKS_ONLY,
            "ACCESSIBILITY_NEEDS_MANUAL_REVIEW:color-contrast-enhanced",
        ),
    )
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.COMPLETED.value


def test_accessibility_scan_failure_is_partial() -> None:
    """A failed axe scan is a material limitation."""
    run, batches = _run(limitations=("ACCESSIBILITY_SCAN_FAILED:https://example.com/",))
    outcome = decide_terminal_outcome(run, batches)
    assert outcome.state == RunState.PARTIAL.value


def test_timeout_is_partial_with_timeout_reason() -> None:
    """RUN_TIMEOUT and WEBSITE_RUN_TIMEOUT keep the timeout message."""
    for code in ("RUN_TIMEOUT", "WEBSITE_RUN_TIMEOUT"):
        run, batches = _run(limitations=(code,))
        outcome = decide_terminal_outcome(run, batches)
        assert outcome.state == RunState.PARTIAL.value
        assert outcome.failure_reason == TIMEOUT_REASON
