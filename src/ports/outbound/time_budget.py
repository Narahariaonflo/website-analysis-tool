"""Contract for a time budget shared across outbound calls."""

from __future__ import annotations

from typing import Callable, Protocol, TypeVar


T = TypeVar("T")


class TimeBudget(Protocol):
    """A fixed point after which a caller stops waiting."""

    def remaining(self) -> float:
        """Return the seconds left, never below zero."""

    def expired(self) -> bool:
        """Return whether the budget is spent."""

    def call(self, operation: Callable[[], T]) -> T:
        """Run blocking work, raising once the budget runs out."""
