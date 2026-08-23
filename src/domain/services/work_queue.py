"""Eligibility rules for the durable PostgreSQL/SQLite run queue."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from domain.value_objects.enums import RunState
from domain.value_objects.work_lease import WorkLease


TERMINAL_RUN_STATES = frozenset(
    {RunState.COMPLETED, RunState.PARTIAL, RunState.FAILED},
)


def is_claimable(
    state: RunState,
    lease: Optional[WorkLease],
    now: datetime,
) -> bool:
    """Return True when a non-terminal run has no live lease."""
    if state in TERMINAL_RUN_STATES:
        return False
    if lease is None:
        return True
    return lease.is_expired(now)
