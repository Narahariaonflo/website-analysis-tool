"""DNS lookups for the crawl planner, bounded by the planning deadline."""

from __future__ import annotations

from typing import Dict, Tuple

from application.resilience.deadline import Deadline, DeadlineExceededError
from ports.outbound.dns_resolver import DnsResolverPort


class PlanningDnsResolver(DnsResolverPort):
    """Resolve each host once per planning pass, never past its deadline.

    Planning only filters candidates. Connections resolve and check again, so a
    cached answer never decides where a request goes.
    """

    def __init__(self, inner: DnsResolverPort, deadline: Deadline) -> None:
        """Store the real resolver and the planning deadline."""
        self._inner = inner
        self._deadline = deadline
        self._answers: Dict[Tuple[str, int], Tuple[str, ...]] = {}

    def resolve(self, hostname: str, port: int) -> Tuple[str, ...]:
        """Return the addresses, raising ``OSError`` once time runs out."""
        key = (hostname, port)
        if key not in self._answers:
            try:
                self._answers[key] = self._deadline.call(
                    lambda: self._inner.resolve(hostname, port),
                )
            except DeadlineExceededError as exc:
                raise TimeoutError("DNS lookup exceeded the planning deadline") from exc
        return self._answers[key]
