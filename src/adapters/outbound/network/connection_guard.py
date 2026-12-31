"""Connection-time Target Policy enforcement shared by every outbound adapter."""

from __future__ import annotations

import socket
from typing import Optional, Tuple
from urllib.parse import urldefrag

from application.resilience.deadline import DeadlineExceededError
from domain.value_objects.operational import PolicyDecision
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.policy import TargetPolicyPort
from ports.outbound.time_budget import TimeBudget


DNS_FAILURE_CODE = "DNS_RESOLUTION_FAILED"
# Smallest slice of a shared budget offered to one of several addresses.
_MIN_CONNECT_SHARE_SECONDS = 2.0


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

    def evaluate(
        self,
        url: str,
        budget: Optional[TimeBudget] = None,
    ) -> PolicyDecision:
        """Apply policy, giving up on its DNS lookup when the budget runs out."""
        if budget is None:
            return self._target_policy.evaluate(url)
        try:
            return budget.call(lambda: self._target_policy.evaluate(url))
        except DeadlineExceededError as exc:
            raise TimeoutError("DNS lookup exceeded the fetch deadline") from exc

    def check_url(self, url: str, budget: Optional[TimeBudget] = None) -> None:
        """Raise when a URL (fragment is never sent) is outside policy."""
        decision = self.evaluate(urldefrag(url).url, budget)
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
        budget: Optional[TimeBudget] = None,
    ) -> socket.socket:
        """Return a socket to an approved address; the name is never re-resolved.

        ``timeout_seconds`` applies to each socket operation. ``budget`` also
        bounds the lookup and all connect attempts together.
        """
        authority = f"[{host}]" if ":" in host else host
        decision = self.evaluate(f"{scheme}://{authority}:{port}/", budget)
        if not decision.allowed:
            if decision.code == DNS_FAILURE_CODE:
                raise OSError(DNS_FAILURE_CODE)
            if self._logger is not None:
                self._logger.warning(
                    "target_policy.connection_blocked",
                    {"host": host, "port": port, "policy_code": decision.code},
                )
            raise TargetBlockedError(decision.code)
        return self._dial(
            decision.approved_addresses,
            port,
            timeout_seconds,
            budget,
        )

    def _dial(
        self,
        addresses: Tuple[str, ...],
        port: int,
        timeout_seconds: float,
        budget: Optional[TimeBudget],
    ) -> socket.socket:
        """Try each approved address until one accepts."""
        failure: OSError = OSError("no approved address")
        for index, address in enumerate(addresses):
            attempt = timeout_seconds
            if budget is not None:
                attempt = min(attempt, _share(budget, len(addresses) - index))
                if attempt <= 0:
                    raise TimeoutError("connect exceeded the fetch deadline")
            try:
                connection = socket.create_connection((address, port), attempt)
            except OSError as exc:
                failure = exc
                continue
            connection.settimeout(timeout_seconds)
            return connection
        raise failure


def _share(budget: TimeBudget, addresses_left: int) -> float:
    """Split what is left so a silent address cannot starve the next one."""
    remaining = budget.remaining()
    return min(remaining, max(remaining / addresses_left, _MIN_CONNECT_SHARE_SECONDS))
