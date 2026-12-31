"""Unit tests for run-scoped link-check memoization."""

from __future__ import annotations

from threading import Event, Thread
from typing import Any, List

from adapters.outbound.network.http_link_check import HttpLinkCheckAdapter
from application.agent_services.broken_link_agent import BrokenLinkAgentService
from application.agent_services.cached_link_check import CachedLinkCheck
from application.agents.contracts import AgentTask, PageEvidenceRef
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import AgentKind
from domain.value_objects.operational import PolicyDecision
from domain.value_objects.scan import ScanPreferences
from ports.outbound.results import LinkCheckResult


class RecordingLinkCheck:
    """Record every inner probe."""

    def __init__(self, status_code: int = 200) -> None:
        """Initialize the call log and returned status."""
        self.targets: List[str] = []
        self._status_code = status_code

    def check(self, source_url: str, target_url: str) -> LinkCheckResult:
        """Append the target and return a configured result."""
        self.targets.append(target_url)
        return LinkCheckResult(
            source_url=source_url,
            target_url=target_url,
            status_code=self._status_code,
            redirect_chain=(target_url,),
        )


class DenyPolicy:
    """Deny every target without calling the network."""

    def evaluate(self, target_url: str) -> PolicyDecision:
        """Return deny."""
        return PolicyDecision(allowed=False, code="DENIED")


def _task(page_url: str, links: tuple[str, ...]) -> AgentTask:
    """Build a broken-link task for one page."""
    return AgentTask(
        run_id="run",
        tenant_id="tenant",
        agent_name=AgentKind.BROKEN_LINK,
        page_target=PageTarget(page_url, 0),
        scan_preferences=ScanPreferences(1, 0),
        page_evidence=PageEvidenceRef(
            page_url=page_url,
            dom_summary="<html></html>",
            discovered_links=links,
        ),
    )


class RecordingLogger:
    """Capture structured log events."""

    def __init__(self) -> None:
        """Initialize the event list."""
        self.events: List[tuple[str, object]] = []

    def debug(self, event: str, context: object = None) -> None:
        """Ignore debug events."""

    def info(self, event: str, context: object = None) -> None:
        """Record info events."""
        self.events.append((event, context))

    def warning(self, event: str, context: object = None) -> None:
        """Ignore warnings."""

    def error(self, event: str, context: object = None) -> None:
        """Ignore errors."""


def test_overlapping_pages_probe_each_unique_target_once() -> None:
    """Shared mega-nav hrefs must not be probed again on the next page."""
    inner = RecordingLinkCheck()
    cache = CachedLinkCheck(inner)
    logger = RecordingLogger()
    agent = BrokenLinkAgentService(cache, logger=logger)
    shared = "https://example.com/nav"
    unique_a = "https://example.com/a"
    unique_b = "https://example.com/b"
    agent.execute(
        _task("https://example.com/page-a", (shared, unique_a)),
    )
    second = agent.execute(
        _task("https://example.com/page-b", (shared, unique_b)),
    )
    assert inner.targets == [shared, unique_a, unique_b]
    assert cache.snapshot() == (1, 3)
    assert second.findings == ()
    assert second.warnings == ()
    assert logger.events[-1][0] == "broken_link.cache_stats"
    context = logger.events[-1][1]
    assert isinstance(context, dict)
    assert context["cache_hits"] == 1
    assert context["cache_misses"] == 3
    assert context["page_url"] == "https://example.com/page-b"


def test_cached_result_keeps_current_page_as_source() -> None:
    """Findings on a later page must cite that page, not the first probe."""
    inner = RecordingLinkCheck(status_code=404)
    agent = BrokenLinkAgentService(CachedLinkCheck(inner))
    first = agent.execute(_task("https://example.com/page-a", ("https://example.com/x",)))
    second = agent.execute(_task("https://example.com/page-b", ("https://example.com/x",)))
    assert len(inner.targets) == 1
    assert "source=https://example.com/page-a" in first.findings[0].evidence[0].summary
    assert "source=https://example.com/page-b" in second.findings[0].evidence[0].summary


def test_cache_hit_after_first_completion_from_another_thread() -> None:
    """A later concurrent caller must not probe a completed target again."""
    inner = RecordingLinkCheck()
    cached = CachedLinkCheck(inner)
    cached.check("https://example.com/a", "https://example.com/nav")
    hits: List[LinkCheckResult] = []

    def _read() -> None:
        hits.append(cached.check("https://example.com/b", "https://example.com/nav"))

    workers = [Thread(target=_read) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert inner.targets == ["https://example.com/nav"]
    assert all(item.source_url == "https://example.com/b" for item in hits)


def test_denied_targets_are_not_probed_on_cache_miss_or_hit() -> None:
    """Policy denial must skip HTTP on the first and cached checks."""
    calls = {"count": 0}

    def opener(request: Any, timeout: int) -> Any:
        calls["count"] += 1
        raise AssertionError("denied targets must not use the opener")

    adapter = CachedLinkCheck(
        HttpLinkCheckAdapter(
            DenyPolicy(),
            timeout_seconds=1,
            max_redirects=1,
            opener_factory=lambda _deadline: opener,
        ),
    )
    first = adapter.check("https://example.com/a", "https://evil.example/")
    second = adapter.check("https://example.com/b", "https://evil.example/")
    assert first.status_code == 0
    assert second.status_code == 0
    assert second.source_url == "https://example.com/b"
    assert calls["count"] == 0
    assert adapter.snapshot() == (1, 1)


def test_distinct_targets_are_still_probed() -> None:
    """Cache must not collapse different hrefs."""
    inner = RecordingLinkCheck()
    cached = CachedLinkCheck(inner)
    cached.check("https://example.com/", "https://example.com/one")
    cached.check("https://example.com/", "https://example.com/two")
    assert inner.targets == [
        "https://example.com/one",
        "https://example.com/two",
    ]
    assert cached.snapshot() == (0, 2)


def test_in_flight_checks_for_the_same_url_share_one_probe() -> None:
    """Two concurrent first hits must coalesce onto one inner check."""
    started = Event()
    release = Event()

    class BlockingLinkCheck:
        def check(self, source_url: str, target_url: str) -> LinkCheckResult:
            started.set()
            release.wait(timeout=2)
            return LinkCheckResult(
                source_url=source_url,
                target_url=target_url,
                status_code=200,
                redirect_chain=(target_url,),
            )

    cached = CachedLinkCheck(BlockingLinkCheck())
    results: List[LinkCheckResult] = []

    def _probe(source: str) -> None:
        results.append(cached.check(source, "https://example.com/nav"))

    first = Thread(target=_probe, args=("https://example.com/a",))
    second = Thread(target=_probe, args=("https://example.com/b",))
    first.start()
    assert started.wait(timeout=2)
    second.start()
    release.set()
    first.join()
    second.join()
    assert cached.snapshot() == (1, 1)
    assert {item.source_url for item in results} == {
        "https://example.com/a",
        "https://example.com/b",
    }


def test_host_case_is_normalized_for_cache_keys() -> None:
    """Equivalent hosts must share one probe."""
    inner = RecordingLinkCheck()
    cached = CachedLinkCheck(inner)
    cached.check("https://example.com/", "https://Example.COM/nav")
    cached.check("https://example.com/", "https://example.com/nav")
    assert inner.targets == ["https://Example.COM/nav"]
