"""DNS and TCP connect stand-ins that hang the way an unresponsive network does."""

from __future__ import annotations

import socket
import time
from threading import Event, Lock
from typing import Any, Dict, List, Optional, Tuple


STALL_SECONDS = 5.0
# Public addresses, so the real Target Policy approves them.
PUBLIC_ADDRESSES = ("93.184.216.34", "93.184.216.35", "93.184.216.36")


class StallingResolver:
    """Answer a set number of lookups, then hang on every later one."""

    def __init__(
        self,
        answers_before_stall: int = 0,
        answers: Optional[Dict[str, Tuple[str, ...]]] = None,
    ) -> None:
        """IP literals, and names without an entry, resolve to themselves."""
        self._remaining = answers_before_stall
        self._answers = answers or {}
        self._lock = Lock()
        self.release = Event()

    def resolve(self, hostname: str, port: int) -> Tuple[str, ...]:
        """Return the configured addresses, hanging once the allowance is used."""
        with self._lock:
            self._remaining -= 1
            stall = self._remaining < 0
        if stall:
            self.release.wait(STALL_SECONDS)
        return self._answers.get(hostname, (hostname,))


class ConnectRecorder:
    """Replace ``socket.create_connection``: chosen addresses never answer."""

    def __init__(self, reachable: Optional[Dict[str, Tuple[str, int]]] = None) -> None:
        """`reachable` maps an approved address to a real local listener."""
        self.timeouts: List[float] = []
        self.addresses: List[str] = []
        self._reachable = reachable or {}
        self._real = socket.create_connection

    def __call__(self, address: Any, timeout: float, *args: Any) -> socket.socket:
        """Record the attempt and either connect locally or time out."""
        host = address[0]
        if host not in PUBLIC_ADDRESSES:
            return self._real(address, timeout, *args)
        self.addresses.append(host)
        self.timeouts.append(timeout)
        if host in self._reachable:
            return self._real(self._reachable[host], timeout, *args)
        time.sleep(min(timeout, STALL_SECONDS))
        raise TimeoutError("connect timed out")
