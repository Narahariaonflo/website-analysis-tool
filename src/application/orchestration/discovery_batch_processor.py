"""Bounded parallel HTML discovery for one crawl-plan depth."""

from __future__ import annotations

from concurrent.futures import ALL_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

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

    def fetch_batch(self, urls: Sequence[str]) -> Tuple[DiscoveryPageResult, ...]:
        """Discover links for every URL, waiting for the full batch before return.

        Per-URL ``discover`` exceptions become ``error`` with empty ``links``.
        This method does not re-raise those exceptions. Results stay in input
        order. Sibling workers are never cancelled.
        """
        if not urls:
            return ()
        workers = min(len(urls), self._max_in_flight)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(self._discover_one, url) for url in urls]
            wait(futures, return_when=ALL_COMPLETED)
            return tuple(future.result() for future in futures)

    def _discover_one(self, url: str) -> DiscoveryPageResult:
        """Run one discover call and convert exceptions into a failed page result."""
        try:
            links = tuple(self._link_discovery.discover(url))
        except Exception as exc:
            return DiscoveryPageResult(url=url, links=(), error=exc)
        return DiscoveryPageResult(url=url, links=links, error=None)
