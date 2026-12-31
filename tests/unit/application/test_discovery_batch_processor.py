"""Unit tests for same-depth discovery batching and failure isolation."""

from __future__ import annotations

import threading
import time
from typing import Tuple

from application.orchestration.discovery_batch_processor import (
    DiscoveryBatchProcessor,
)
from ports.outbound.results import DiscoveredLink


def test_fetch_batch_returns_empty_for_no_urls() -> None:
    """An empty input must not start workers."""

    class UnusedDiscovery:
        def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
            raise AssertionError(f"unexpected discover for {page_url}")

    assert DiscoveryBatchProcessor(UnusedDiscovery(), max_in_flight=8).fetch_batch(
        (),
    ) == ()


def test_fetch_batch_preserves_input_order() -> None:
    """Results follow submission order, not worker completion order."""

    class SlowThenFast:
        def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
            if page_url.endswith("/first"):
                time.sleep(0.05)
            return (DiscoveredLink(f"{page_url}/child"),)

    results = DiscoveryBatchProcessor(SlowThenFast(), max_in_flight=8).fetch_batch(
        (
            "https://example.com/first",
            "https://example.com/second",
        ),
    )
    assert [item.url for item in results] == [
        "https://example.com/first",
        "https://example.com/second",
    ]
    assert results[0].error is None
    assert results[1].error is None


def test_fetch_batch_keeps_sibling_successes_when_one_url_raises() -> None:
    """A raising discover call must not drop other URLs in the same batch."""

    class MixedDiscovery:
        def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
            if page_url.endswith("/bad"):
                raise RuntimeError("forced failure")
            return (DiscoveredLink(f"{page_url}/ok"),)

    results = DiscoveryBatchProcessor(MixedDiscovery(), max_in_flight=8).fetch_batch(
        (
            "https://example.com/good-a",
            "https://example.com/bad",
            "https://example.com/good-b",
        ),
    )
    assert len(results) == 3
    assert results[0].error is None
    assert results[0].links == (DiscoveredLink("https://example.com/good-a/ok"),)
    assert results[1].error is not None
    assert results[1].links == ()
    assert type(results[1].error).__name__ == "RuntimeError"
    assert results[2].error is None
    assert results[2].links == (DiscoveredLink("https://example.com/good-b/ok"),)


def test_fetch_batch_respects_max_in_flight() -> None:
    """Worker count cannot exceed the configured in-flight ceiling."""

    class CountingDiscovery:
        def __init__(self) -> None:
            self._lock = threading.Lock()
            self.current = 0
            self.max_seen = 0

        def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
            with self._lock:
                self.current += 1
                self.max_seen = max(self.max_seen, self.current)
            time.sleep(0.04)
            with self._lock:
                self.current -= 1
            return ()

    discovery = CountingDiscovery()
    urls = tuple(f"https://example.com/p{index}" for index in range(6))
    DiscoveryBatchProcessor(discovery, max_in_flight=2).fetch_batch(urls)
    assert discovery.max_seen <= 2
    assert discovery.max_seen >= 1
