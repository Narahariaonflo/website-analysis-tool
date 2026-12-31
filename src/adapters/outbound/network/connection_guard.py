"""Connection-time Target Policy enforcement shared by every outbound adapter."""

from __future__ import annotations

import socket
from typing import Optional
from urllib.parse import urldefrag

from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.policy import TargetPolicyPort


DNS_FAILURE_CODE = "DNS_RESOLUTION_FAILED"


class TargetBlockedError(Exception):
    """Target Policy refused a destination; deliberately not an OSError."""

    def __init__(self, code: str) -> None:
        """Keep only the safe policy code."""
        super().__init__(code)
        self.code = code


class ConnectionGuard:
    """Resolve once, apply policy, and connect to the approved address itself."""

    def __init__(
        self,
        target_policy: TargetPolicyPort,
        logger: Optional[StructuredLoggerPort] = None,
    ) -> None:
        """Store the policy and an optional denial logger."""
        self._target_policy = target_policy
        self._logger = logger

    def check_url(self, url: str) -> None:
        """Raise when a URL (fragment is never sent) is outside policy."""
        decision = self._target_policy.evaluate(urldefrag(url).url)
        if decision.allowed:
            return
        if decision.code == DNS_FAILURE_CODE:
            raise OSError(DNS_FAILURE_CODE)
        raise TargetBlockedError(decision.code)

    def connect(
        self,
        scheme: str,
        host: str,
        port: int,
        timeout_seconds: float,
    ) -> socket.socket:
        """Return a socket to an approved address; the name is never re-resolved."""
        authority = f"[{host}]" if ":" in host else host
        decision = self._target_policy.evaluate(f"{scheme}://{authority}:{port}/")
        if not decision.allowed:
            if decision.code == DNS_FAILURE_CODE:
                raise OSError(DNS_FAILURE_CODE)
            if self._logger is not None:
                self._logger.warning(
                    "target_policy.connection_blocked",
                    {"host": host, "port": port, "policy_code": decision.code},
                )
            raise TargetBlockedError(decision.code)
        failure: OSError = OSError("no approved address")
        for address in decision.approved_addresses:
            try:
                return socket.create_connection((address, port), timeout_seconds)
            except OSError as exc:
                failure = exc
        raise failure
