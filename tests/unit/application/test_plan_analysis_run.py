"""Unit tests for crawl planning use case persistence."""

from __future__ import annotations

from typing import Mapping, Optional, Tuple

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.dto.analysis import StartAnalysisRequest
from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.crawl_planner import CrawlPlannerService
from application.orchestration.discovery_batch_processor import DiscoveryBatchProcessor
from application.use_cases.plan_analysis_run import PlanAnalysisRun
from application.use_cases.start_analysis_run import StartAnalysisRun
from application.use_cases.validate_analysis_run import ValidateAnalysisRun
from domain.entities.analysis_run import AnalysisRun
from domain.value_objects.operational import BudgetDecision, LimitSnapshot, PolicyDecision
from ports.outbound.results import DiscoveredLink
from tests.support.open_site_discovery import OpenSiteDiscovery


class FakeRepository:
    """In-memory tenant-scoped repository."""

    def __init__(self) -> None:
        """Initialize storage."""
        self.run: Optional[AnalysisRun] = None

    def save_run(self, run: AnalysisRun) -> None:
        """Persist a run."""
        self.run = run

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        """Return the matching tenant-scoped run."""
        if self.run and self.run.tenant_id == tenant_id and self.run.run_id == run_id:
            return self.run
        return None

    def count_unfinished(self) -> int:
        """Test doubles report an empty global queue."""
        return 0


class AllowAllPolicy:
    """Allow every evaluated target."""

    def evaluate(self, target_url: str) -> PolicyDecision:
        """Return an allow decision."""
        return PolicyDecision(allowed=True, code="TARGET_ALLOWED")


class LenientGovernor:
    """Allow preference validation and reservation."""

    def validate_preferences(self, max_pages: int, max_depth: int) -> BudgetDecision:
        """Allow preferences."""
        return BudgetDecision(allowed=True, code="PREFERENCES_ALLOWED")

    def reserve(
        self,
        run_id: str,
        reservation_id: str,
        amounts: Mapping[str, float],
    ) -> BudgetDecision:
        """Allow reservation."""
        return BudgetDecision(allowed=True, code="BUDGET_RESERVED")

    def reconcile(
        self,
        run_id: str,
        reservation_id: str,
        actual: Mapping[str, float],
    ) -> LimitSnapshot:
        """Return an unused snapshot."""
        return LimitSnapshot(policy_version="test", values={"pages": 0.0})


class FakeDiscovery:
    """Return deterministic same-origin discoveries."""

    def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
        """Return child links for the seed page only."""
        if page_url in {"https://example.com", "https://example.com/"}:
            return (
                DiscoveredLink("https://example.com/a"),
                DiscoveredLink("https://example.com/b"),
                DiscoveredLink("https://other.example/x"),
            )
        return ()


class RecordingLogger:
    """Record structured events."""

    def __init__(self) -> None:
        """Initialize event storage."""
        self.events: list[str] = []
        self.contexts: list[dict[str, object]] = []

    def info(self, event: str, context: Optional[Mapping[str, object]] = None) -> None:
        """Record info events."""
        self.events.append(event)
        self.contexts.append(dict(context or {}))

    def error(self, event: str, context: Optional[Mapping[str, object]] = None) -> None:
        """Record error events."""
        self.events.append(event)

    def warning(
        self,
        event: str,
        context: Optional[Mapping[str, object]] = None,
    ) -> None:
        """Record warning events."""
        self.events.append(event)

    def debug(self, event: str, context: Optional[Mapping[str, object]] = None) -> None:
        """Ignore debug events."""


def _sanitizer() -> CandidateUrlSanitizer:
    """Skip CSS/fonts/calendar feeds in planning tests."""
    return CandidateUrlSanitizer(
        non_document_extensions=frozenset({"css", "js", "woff", "woff2"}),
        non_document_query_parameters=frozenset({"ical"}),
    )


def _plan_use_case(
    repository: FakeRepository,
    logger: RecordingLogger,
    policy: AllowAllPolicy,
    discovery: object,
    max_discovered_urls: int = 20,
    denied_path_prefixes: frozenset[str] = frozenset({"/admin"}),
) -> PlanAnalysisRun:
    """Build the planning use case with a bounded discovery batch processor."""
    return PlanAnalysisRun(
        repository=repository,
        crawl_planner=CrawlPlannerService(
            target_policy=policy,
            max_discovered_urls=max_discovered_urls,
            denied_path_prefixes=denied_path_prefixes,
            tracking_query_parameters=frozenset({"utm_source"}),
            candidate_sanitizer=_sanitizer(),
        ),
        discovery_batch_processor=DiscoveryBatchProcessor(
            link_discovery=discovery,
            max_in_flight=8,
        ),
        candidate_sanitizer=_sanitizer(),
        logger=logger,
        max_discovered_urls=max_discovered_urls,
        page_analysis_batch_size=20,
        planning_timeout_seconds=300,
        site_discovery=OpenSiteDiscovery(),
        planning_policy=lambda _deadline: policy,
        max_lighthouse_pages_per_run=2,
    )


def test_plan_analysis_run_persists_bounded_queue() -> None:
    """Planning should persist pages, coverage, and explicit limitations."""
    repository = FakeRepository()
    logger = RecordingLogger()
    policy = AllowAllPolicy()
    run = StartAnalysisRun(
        repository=repository,
        logger=logger,
        max_queued_runs_global=100,
    ).execute(
        StartAnalysisRequest("tenant-a", "https://example.com", 2, 1),
    )
    ValidateAnalysisRun(
        repository=repository,
        target_policy=policy,
        cost_governor=LenientGovernor(),
        logger=logger,
        metrics=InMemoryMetricsAdapter("test"),
    ).execute("tenant-a", run.run_id)

    _plan_use_case(repository, logger, policy, FakeDiscovery()).execute(
        "tenant-a",
        run.run_id,
    )

    planned = repository.run
    assert planned is not None
    assert planned.state.value == "PLANNING"
    assert [page.url for page in planned.pages] == [
        "https://example.com/",
        "https://example.com/a",
    ]
    assert planned.coverage.pages_planned == 2
    assert "MAX_PAGES_REACHED" in planned.summary["limitations"]
    assert logger.events[-1] == "analysis_run.planned"
    assert logger.contexts[-1]["page_analysis_batch_size"] == 20
    assert logger.contexts[-1]["pages_planned"] == 2

    _plan_use_case(repository, logger, policy, FakeDiscovery()).execute(
        "tenant-a",
        run.run_id,
    )

    assert repository.run is not None
    assert [page.url for page in repository.run.pages] == [
        "https://example.com/",
        "https://example.com/a",
    ]


def test_plan_discovery_stops_at_max_discovered_urls() -> None:
    """HTTP discovery frontier cannot exceed the discovered-URL ceiling."""

    class WideDiscovery:
        def discover(self, page_url: str, caller_budget: object = None):
            if page_url.endswith("example.com/"):
                return tuple(
                    DiscoveredLink(f"https://example.com/p{index}")
                    for index in range(20)
                )
            return ()

    repository = FakeRepository()
    logger = RecordingLogger()
    policy = AllowAllPolicy()
    run = StartAnalysisRun(
        repository=repository,
        logger=logger,
        max_queued_runs_global=100,
    ).execute(
        StartAnalysisRequest("tenant-a", "https://example.com", 50, 1),
    )
    ValidateAnalysisRun(
        repository=repository,
        target_policy=policy,
        cost_governor=LenientGovernor(),
        logger=logger,
        metrics=InMemoryMetricsAdapter("test"),
    ).execute("tenant-a", run.run_id)
    planner = _plan_use_case(
        repository,
        logger,
        policy,
        WideDiscovery(),
        max_discovered_urls=5,
        denied_path_prefixes=frozenset(),
    )
    planner.execute("tenant-a", run.run_id)
    assert repository.run is not None
    assert repository.run.coverage.pages_discovered <= 5


class PartialFailureDiscovery:
    """Return children for siblings while raising on one same-depth URL."""

    def discover(self, page_url: str, caller_budget: object = None) -> Tuple[DiscoveredLink, ...]:
        """Raise on /b; otherwise return deterministic same-origin links."""
        if page_url.rstrip("/").endswith("/b"):
            raise RuntimeError("forced discovery failure")
        if page_url in {"https://example.com", "https://example.com/"}:
            return (
                DiscoveredLink("https://example.com/a"),
                DiscoveredLink("https://example.com/b"),
                DiscoveredLink("https://example.com/c"),
            )
        if page_url.rstrip("/").endswith("/a"):
            return (DiscoveredLink("https://example.com/a/1"),)
        if page_url.rstrip("/").endswith("/c"):
            return (DiscoveredLink("https://example.com/c/1"),)
        return ()


def test_plan_keeps_sibling_discoveries_when_one_url_raises() -> None:
    """A failed depth-1 fetch must not drop other pages discovered in that batch."""
    repository = FakeRepository()
    logger = RecordingLogger()
    policy = AllowAllPolicy()
    run = StartAnalysisRun(
        repository=repository,
        logger=logger,
        max_queued_runs_global=100,
    ).execute(
        StartAnalysisRequest("tenant-a", "https://example.com", 10, 2),
    )
    ValidateAnalysisRun(
        repository=repository,
        target_policy=policy,
        cost_governor=LenientGovernor(),
        logger=logger,
        metrics=InMemoryMetricsAdapter("test"),
    ).execute("tenant-a", run.run_id)
    _plan_use_case(
        repository,
        logger,
        policy,
        PartialFailureDiscovery(),
        denied_path_prefixes=frozenset(),
    ).execute("tenant-a", run.run_id)
    planned = repository.run
    assert planned is not None
    urls = [page.url for page in planned.pages]
    assert "https://example.com/a" in urls
    assert "https://example.com/c" in urls
    assert "https://example.com/a/1" in urls
    assert "https://example.com/c/1" in urls
    assert "analysis_run.discovery_page_failed" in logger.events

