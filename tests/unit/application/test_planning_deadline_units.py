"""The shared deadline stops waiting without losing finished work."""

from __future__ import annotations

from threading import Event
from typing import Tuple

import pytest

from application.orchestration.discovery_batch_processor import DiscoveryBatchProcessor
from application.resilience.deadline import Deadline, DeadlineExceededError
from ports.outbound.results import DiscoveredLink


def test_call_returns_values_and_propagates_errors() -> None:
    """An operation's own TimeoutError is not mistaken for the deadline."""

    def _time_out() -> None:
        raise TimeoutError("socket")

    assert Deadline(5).call(lambda: 7) == 7
    with pytest.raises(TimeoutError):
        Deadline(5).call(_time_out)


def test_expired_deadline_does_not_start_the_operation() -> None:
    """No new network work begins after the budget is spent."""
    started = []

    with pytest.raises(DeadlineExceededError):
        Deadline(0).call(lambda: started.append(True))

    assert started == []


def test_batch_keeps_finished_pages_and_cancels_unstarted_ones() -> None:
    """One hung page does not discard its siblings or start queued ones."""
    release = Event()
    requested = []

    class Discovery:
        def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
            requested.append(page_url)
            if page_url == "hung":
                release.wait(5)
            return (DiscoveredLink(f"{page_url}/child"),)

    try:
        results = DiscoveryBatchProcessor(Discovery(), max_in_flight=1).fetch_batch(
            ("fast", "hung", "queued"),
            Deadline(0.3),
        )
    finally:
        release.set()

    assert [item.url for item in results] == ["fast", "hung", "queued"]
    assert results[0].links == (DiscoveredLink("fast/child"),)
    assert all(isinstance(item.error, DeadlineExceededError) for item in results[1:])
    assert requested == ["fast", "hung"]
