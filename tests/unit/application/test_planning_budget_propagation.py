"""A fetch cut by the planning deadline must still report the planning timeout."""

from __future__ import annotations

from typing import Callable, List, Mapping, Optional, Tuple, TypeVar

import pytest

from application.discovery import limitations
from application.discovery.robots_loader import RobotsLoader
from application.discovery.sitemap_collector import SitemapCollector, SitemapLimits
from application.orchestration.discovery_batch_processor import DiscoveryBatchProcessor
from application.policy_services.planning_dns_resolver import PlanningDnsResolver
from application.resilience.deadline import Deadline, DeadlineExceededError
from ports.outbound.errors import OutboundOperationError


T = TypeVar("T")


class SpentDuringCall:
    """Run the operation, then report that the budget ran out while it ran."""

    def __init__(self) -> None:
        self.spent = False

    def remaining(self) -> float:
        return 0.0 if self.spent else 60.0

    def expired(self) -> bool:
        return self.spent

    def call(self, operation: Callable[[], T]) -> T:
        try:
            return operation()
        finally:
            self.spent = True


class CutFetcher:
    """Fail as a real adapter does when its sockets are shut down."""

    def __init__(self) -> None:
        self.budgets: List[object] = []

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
        caller_budget: object = None,
    ) -> None:
        self.budgets.append(caller_budget)
        raise OutboundOperationError("FETCH_FAILED", True)


class QuietLogger:
    """Ignore events."""

    def warning(self, event: str, context: Optional[Mapping[str, object]] = None) -> None:
        """Ignore warnings."""


class CountingResolver:
    """Record lookups."""

    def __init__(self) -> None:
        self.lookups: List[str] = []

    def resolve(self, hostname: str, port: int) -> Tuple[str, ...]:
        self.lookups.append(hostname)
        return ("93.184.216.34",)


def test_robots_cut_by_the_deadline_reports_planning_timeout() -> None:
    """The adapter error must not read as an unreachable robots.txt."""
    budget = SpentDuringCall()
    fetcher = CutFetcher()
    outcome = RobotsLoader(fetcher, "orca", 1000, QuietLogger()).load(
        "https://example.com/",
        budget,
    )
    assert outcome.limitations == (limitations.PLANNING_TIMEOUT,)
    assert fetcher.budgets == [budget]


def test_sitemap_cut_by_the_deadline_reports_planning_timeout() -> None:
    """The adapter error must not read as an unavailable sitemap."""
    budget = SpentDuringCall()
    fetcher = CutFetcher()
    collector = SitemapCollector(
        fetcher,
        SitemapLimits(5, 1, 10, 1000, 30),
        lambda url: url,
        QuietLogger(),
    )
    result = collector.collect(
        "https://example.com/",
        (),
        lambda _url: True,
        planning_deadline=budget,
    )
    assert result.limitations == (limitations.PLANNING_TIMEOUT,)
    assert fetcher.budgets == [budget]


def test_empty_page_after_the_deadline_is_reported_as_cut() -> None:
    """A cut HTML fetch returns no links instead of raising."""

    class ExpiringDiscovery:
        def discover(self, page_url: str, caller_budget: Deadline) -> tuple:
            while not caller_budget.expired():
                pass
            return ()

    results = DiscoveryBatchProcessor(ExpiringDiscovery(), 1).fetch_batch(
        ("https://example.com/",),
        Deadline(0.05),
    )
    assert isinstance(results[0].error, DeadlineExceededError)


def test_planning_resolver_looks_each_host_up_once() -> None:
    """Candidates share an origin, so one answer serves the whole pass."""
    inner = CountingResolver()
    resolver = PlanningDnsResolver(inner, Deadline(30))
    assert resolver.resolve("example.com", 443) == resolver.resolve("example.com", 443)
    assert inner.lookups == ["example.com"]


def test_planning_resolver_fails_closed_after_the_deadline() -> None:
    """An unanswered host is an OSError, which Target Policy denies."""
    inner = CountingResolver()
    with pytest.raises(OSError):
        PlanningDnsResolver(inner, Deadline(0)).resolve("example.com", 443)
    assert inner.lookups == []
