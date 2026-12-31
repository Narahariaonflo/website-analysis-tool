"""One time budget shared by every step of a longer operation."""

from __future__ import annotations

from concurrent.futures import Future, wait
import threading
import time
from typing import Callable, TypeVar


T = TypeVar("T")


class DeadlineExceededError(Exception):
    """The shared time budget ran out before the work finished."""


class Deadline:
    """A monotonic point in time after which callers stop waiting."""

    def __init__(
        self,
        seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Start the budget now."""
        self._clock = clock
        self._expires_at = clock() + seconds

    def remaining(self) -> float:
        """Return the seconds left, never below zero."""
        return max(0.0, self._expires_at - self._clock())

    def expired(self) -> bool:
        """Return whether the budget is spent."""
        return self.remaining() <= 0.0

    def call(self, operation: Callable[[], T]) -> T:
        """Run blocking I/O, giving up on it when the budget runs out.

        An abandoned call keeps running on a daemon thread, so ``operation`` must
        be bounded by its own timeout and must not mutate shared state.
        """
        if self.expired():
            raise DeadlineExceededError()
        outcome: "Future[T]" = Future()

        def _run() -> None:
            try:
                outcome.set_result(operation())
            except BaseException as exc:  # handed to the waiting caller
                outcome.set_exception(exc)

        threading.Thread(target=_run, daemon=True).start()
        done, _ = wait((outcome,), timeout=self.remaining())
        if not done:
            raise DeadlineExceededError()
        return outcome.result()
