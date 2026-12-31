"""Cut every connection of one fetch when its overall time budget is spent."""

from __future__ import annotations

import socket
from threading import Lock, Timer
from typing import List

from adapters.outbound.network.connection_guard import ConnectionGuard


class ConnectionDeadline:
    """Guard wrapper that shuts down its sockets once the deadline passes.

    Socket timeouts restart on every received byte, so a server that trickles
    its status line or headers would otherwise hold a worker indefinitely.
    """

    def __init__(self, guard: ConnectionGuard, timeout_seconds: float) -> None:
        """Wrap `guard`; the clock starts when the context is entered."""
        self._guard = guard
        self._lock = Lock()
        self._sockets: List[socket.socket] = []
        self._expired = False
        self._timer = Timer(timeout_seconds, self._expire)
        self._timer.daemon = True

    def __enter__(self) -> "ConnectionDeadline":
        """Start the countdown."""
        self._timer.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Stop the countdown and release the duplicated descriptors."""
        self._timer.cancel()
        with self._lock:
            for handle in self._sockets:
                handle.close()
            self._sockets.clear()

    @property
    def expired(self) -> bool:
        """True once connections were cut; anything read since is incomplete."""
        return self._expired

    def check_url(self, url: str) -> None:
        """Apply Target Policy exactly as the wrapped guard does."""
        self._guard.check_url(url)

    def connect(
        self,
        scheme: str,
        host: str,
        port: int,
        timeout_seconds: float,
    ) -> socket.socket:
        """Connect through the guard and keep a handle that survives TLS wrapping."""
        connection = self._guard.connect(scheme, host, port, timeout_seconds)
        with self._lock:
            if self._expired:
                connection.close()
                raise TimeoutError("document fetch deadline exceeded")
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
