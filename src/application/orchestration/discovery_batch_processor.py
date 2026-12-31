"""Bounded parallel HTML discovery for one crawl-plan depth."""

from __future__ import annotations

from concurrent.futures import ALL_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from application.resilience.deadline import Deadline, DeadlineExceededError
from ports.outbound.link_discovery import LinkDiscoveryPort
from ports.outbound.results import DiscoveredLink


@dataclass(frozen=True)
class DiscoveryPageResult:
    """Links from one URL, or an empty set when that URL failed."""

    url: str
    links: Tuple[DiscoveredLink, ...]
    error: Optional[BaseException] = None


class DiscoveryBatchProcessor:
    """Fetch a batch of page URLs concurrently without dropping sibling successes."""

    def __init__(self, link_discovery: LinkDiscoveryPort, max_in_flight: int) -> None:
        """Store discovery adapter and in-flight ceiling."""
        self._link_discovery = link_discovery
        self._max_in_flight = max_in_flight

    def fetch_batch(
        self,
        urls: Sequence[str],
        deadline: Optional[Deadline] = None,
    ) -> Tuple[DiscoveryPageResult, ...]:
        """Discover links for every URL, waiting for the batch or the deadline.

        Per-URL ``discover`` exceptions become ``error`` with empty ``links``.
        This method does not re-raise those exceptions. Results stay in input
        order. Only the deadline stops the wait: unfinished URLs then carry
        ``DeadlineExceededError`` and unstarted ones are cancelled.
        """
        if not urls:
            return ()
        workers = min(len(urls), self._max_in_flight)
        executor = ThreadPoolExecutor(max_workers=workers)
        try:
            futures = [
                executor.submit(self._discover_one, url, deadline) for url in urls
            ]
            done, _ = wait(
                futures,
                timeout=None if deadline is None else deadline.remaining(),
                return_when=ALL_COMPLETED,
            )
            return tuple(
                future.result()
                if future in done
                else DiscoveryPageResult(url, (), DeadlineExceededError())
                for url, future in zip(urls, futures)
            )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    def _discover_one(
        self,
        url: str,
        deadline: Optional[Deadline],
    ) -> DiscoveryPageResult:
        """Run one discover call and convert exceptions into a failed page result."""
        try:
            links = tuple(self._link_discovery.discover(url, deadline))
        except Exception as exc:
            return DiscoveryPageResult(url=url, links=(), error=exc)
        # A fetch cut by the deadline yields no links rather than raising.
        if not links and deadline is not None and deadline.expired():
            return DiscoveryPageResult(url, (), DeadlineExceededError())
        return DiscoveryPageResult(url=url, links=links, error=None)
