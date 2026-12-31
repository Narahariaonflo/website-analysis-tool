"""Structured start/finish/interrupt logs around one inspection batch."""

from __future__ import annotations

import time
import traceback
from contextlib import contextmanager
from typing import Iterator, Optional, Protocol, Sequence

from ports.outbound.logger import StructuredLoggerPort


class BatchOutcomeView(Protocol):
    """Fields of a batch result that the lifecycle log reports."""

    state: str
    pages_completed: int
    pages_failed: int
    limitations: Sequence[str]


class BatchLifecycle:
    """Collect the outcome so the finish log can report it."""

    def __init__(self) -> None:
        """Start with no outcome recorded."""
        self.outcome: Optional[BatchOutcomeView] = None

    def finish(self, outcome: BatchOutcomeView) -> None:
        """Record the batch result for the finish log."""
        self.outcome = outcome


@contextmanager
def batch_lifecycle_log(
    logger: StructuredLoggerPort,
    tenant_id: str,
    run_id: str,
    batch_index: int,
    batch_attempt: int,
    pages_in_batch: int,
) -> Iterator[BatchLifecycle]:
    """Log batch start, then finish (with outcome) or interruption (then re-raise)."""
    base = {
        "tenant_id": tenant_id,
        "scan_run_id": run_id,
        "batch_index": batch_index,
        "batch_attempt": batch_attempt,
    }
    logger.info("analysis_run.batch_started", {**base, "pages_in_batch": pages_in_batch})
    started = time.monotonic()
    lifecycle = BatchLifecycle()
    try:
        yield lifecycle
    except BaseException as exc:
        logger.error(
            "analysis_run.batch_interrupted",
            {
                **base,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "cause_type": type(exc).__name__,
                "cause_message": str(exc),
                "traceback": traceback.format_exc(),
            },
        )
        raise
    outcome = lifecycle.outcome
    logger.info(
        "analysis_run.batch_finished",
        {
            **base,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "state": outcome.state if outcome is not None else None,
            "pages_completed": outcome.pages_completed if outcome is not None else None,
            "pages_failed": outcome.pages_failed if outcome is not None else None,
            "limitation_count": len(outcome.limitations) if outcome is not None else None,
        },
    )
