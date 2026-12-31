"""Cut every connection of one fetch when its overall time budget is spent."""

from __future__ import annotations

import socket
from threading import Lock, Timer
from typing import List, Optional

from adapters.outbound.network.connection_guard import ConnectionGuard
from application.resilience.deadline import Deadline
from domain.value_objects.operational import PolicyDecision
from ports.outbound.time_budget import TimeBudget


class ConnectionDeadline:
    """One budget for a fetch: DNS, connects, and everything read afterwards.

    Socket timeouts restart on every received byte, so a server that trickles
    its status line or headers would otherwise hold a worker indefinitely.
    """

    def __init__(
        self,
        guard: ConnectionGuard,
        timeout_seconds: float,
        caller_budget: Optional[TimeBudget] = None,
    ) -> None:
        """Wrap `guard`; a caller's budget can only shorten the timeout."""
        self._guard = guard
        self._timeout_seconds = timeout_seconds
        self._caller_budget = caller_budget
        self._lock = Lock()
        self._sockets: List[socket.socket] = []
        self._expired = False
        self._budget: Optional[Deadline] = None
        self._timer: Optional[Timer] = None

    def __enter__(self) -> "ConnectionDeadline":
        """Start the countdown."""
        seconds = self._timeout_seconds
        if self._caller_budget is not None:
            seconds = min(seconds, self._caller_budget.remaining())
        self._budget = Deadline(seconds)
        self._timer = Timer(seconds, self._expire)
        self._timer.daemon = True
        self._timer.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Stop the countdown and release the duplicated descriptors."""
        if self._timer is not None:
            self._timer.cancel()
        with self._lock:
            for handle in self._sockets:
                handle.close()
            self._sockets.clear()

    @property
    def expired(self) -> bool:
        """True once connections were cut; anything read since is incomplete."""
        return self._expired

    def evaluate(self, url: str) -> PolicyDecision:
        """Return the policy verdict, with its DNS lookup inside the budget."""
        return self._guard.evaluate(url, self._budget)

    def check_url(self, url: str) -> None:
        """Apply Target Policy exactly as the wrapped guard does."""
        self._guard.check_url(url, self._budget)

    def connect(
        self,
        scheme: str,
        host: str,
        port: int,
        timeout_seconds: float,
    ) -> socket.socket:
        """Connect through the guard and keep a handle that survives TLS wrapping."""
        connection = self._guard.connect(
            scheme,
            host,
            port,
            timeout_seconds,
            self._budget,
        )
        with self._lock:
            if self._expired:
                connection.close()
                raise TimeoutError("fetch deadline exceeded")
            self._sockets.append(connection.dup())
        return connection

    def _expire(self) -> None:
        """Mark first, then shut down, so a woken reader always sees the flag."""
        with self._lock:
            self._expired = True
            for handle in self._sockets:
                try:
                    handle.shutdown(socket.SHUT_RDWR)
                except OSError:
                    # The peer already closed this hop; nothing is left to cut.
                    continue
