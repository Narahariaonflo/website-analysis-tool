"""Why dense storefronts issue far more HTTP calls than max_pages/max_depth.

TravisMathew-style mega-nav pages expose dozens of same-origin hrefs on the
home document. Planning currently fetches the discovery frontier up to
MAX_DISCOVERED_URLS and ignores max_pages. Broken-link checks then probe every
href on each scanned page, independent of crawl depth.
"""

from __future__ import annotations

import os
import threading
from typing import List, Tuple
from urllib.parse import urlsplit

import pytest

from adapters.outbound.network.html_link_discovery import HtmlLinkDiscovery
from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.agent_services.broken_link_agent import BrokenLinkAgentService
from application.agents.contracts import AgentTask, PageEvidenceRef
from application.dto.analysis import StartAnalysisRequest
from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.crawl_planner import CrawlPlannerService
from application.orchestration.discovery_batch_processor import DiscoveryBatchProcessor
from application.use_cases.plan_analysis_run import PlanAnalysisRun
from application.use_cases.start_analysis_run import StartAnalysisRun
from application.use_cases.validate_analysis_run import ValidateAnalysisRun
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import AgentKind
from domain.value_objects.operational import BudgetDecision, LimitSnapshot, PolicyDecision
from domain.value_objects.scan import ScanPreferences
from ports.outbound.results import LinkCheckResult
from tests.support.open_site_discovery import OpenSiteDiscovery
from tests.unit.application.test_plan_analysis_run import (
    AllowAllPolicy,
    FakeRepository,
    LenientGovernor,
    RecordingLogger,
)

TRAVISMATHEW_HOME = "https://www.travismathew.com/"
SAME_ORIGIN_NAV_COUNT = 80
MAX_DISCOVERED_URLS = 200


def _origin(url: str) -> Tuple[str, str, int]:
    """Return scheme, host, and default port for same-origin comparison."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    return (
        scheme,
        (parts.hostname or "").lower(),
        parts.port or (443 if scheme == "https" else 80),
    )


def travismathew_style_home_html(nav_count: int = SAME_ORIGIN_NAV_COUNT) -> str:
    """Build a mega-nav homepage similar to travismathew.com."""
    items = [
        f'<a href="/collections/mens-{index}">Men {index}</a>'
        for index in range(nav_count)
    ]
    items.append('<a href="/cart">Cart</a>')
    items.append('<a href="/account/login">Login</a>')
    items.append('<a href="https://cdn.travismathew.com/asset.css">css</a>')
    items.append('<a href="https://www.instagram.com/travismathew">social</a>')
    return "<html><body>" + "".join(items) + "</body></html>"


class RecordingFetcher:
    """Record every HTML fetch issued during planning."""

    def __init__(self, home_html: str) -> None:
        """Store the homepage document served for the seed URL."""
        self.home_html = home_html
        self.fetched: List[str] = []
        self._lock = threading.Lock()

    def fetch(self, url: str, caller_budget: object = None) -> str:
        """Return homepage HTML for the seed and empty child documents."""
        with self._lock:
            self.fetched.append(url)
        normalized = url.rstrip("/") + "/"
        if normalized == TRAVISMATHEW_HOME:
            return self.home_html
        return "<html></html>"


def _plan_run(
    max_pages: int,
    max_depth: int,
    discovery: object,
) -> FakeRepository:
    """Create, validate, and plan one run against the recording discovery."""
    repository = FakeRepository()
    logger = RecordingLogger()
    policy = AllowAllPolicy()
    run = StartAnalysisRun(
        repository=repository,
        logger=logger,
        max_queued_runs_global=100,
    ).execute(
        StartAnalysisRequest("tenant-a", TRAVISMATHEW_HOME, max_pages, max_depth),
    )
    ValidateAnalysisRun(
        repository=repository,
        target_policy=policy,
        cost_governor=LenientGovernor(),
        logger=logger,
        metrics=InMemoryMetricsAdapter("test"),
    ).execute("tenant-a", run.run_id)
    PlanAnalysisRun(
        repository=repository,
        crawl_planner=CrawlPlannerService(
            target_policy=policy,
            max_discovered_urls=MAX_DISCOVERED_URLS,
            denied_path_prefixes=frozenset({"/cart", "/checkout", "/account"}),
            tracking_query_parameters=frozenset({"utm_source"}),
            candidate_sanitizer=CandidateUrlSanitizer(
                non_document_extensions=frozenset({"css", "js", "woff2"}),
                non_document_query_parameters=frozenset({"ical"}),
            ),
        ),
        discovery_batch_processor=DiscoveryBatchProcessor(
            link_discovery=discovery,
            max_in_flight=8,
        ),
        candidate_sanitizer=CandidateUrlSanitizer(
            non_document_extensions=frozenset({"css", "js", "woff2"}),
            non_document_query_parameters=frozenset({"ical"}),
        ),
        logger=logger,
        max_discovered_urls=MAX_DISCOVERED_URLS,
        page_analysis_batch_size=20,
        planning_timeout_seconds=300,
        site_discovery=OpenSiteDiscovery(),
        planning_policy=lambda _deadline: policy,
        max_lighthouse_pages_per_run=10,
    ).execute("tenant-a", run.run_id)
    return repository


def test_depth_one_discovery_fetches_the_full_nav_not_max_pages() -> None:
    """max_pages=3 and max_depth=1 still HTTP-fetch every same-origin nav URL."""
    fetcher = RecordingFetcher(travismathew_style_home_html())
    discovery = HtmlLinkDiscovery(fetcher.fetch)
    repository = _plan_run(max_pages=3, max_depth=1, discovery=discovery)
    planned = repository.run
    assert planned is not None
    assert planned.preferences.max_pages == 3
    assert planned.preferences.max_depth == 1
    assert planned.coverage.pages_planned == 3
    assert len(fetcher.fetched) == 1 + SAME_ORIGIN_NAV_COUNT + 2
    assert any(url.endswith("/cart") for url in fetcher.fetched)
    assert any("/account/login" in url for url in fetcher.fetched)
    assert not any(page.url.endswith("/cart") for page in planned.pages)
    assert len(fetcher.fetched) > planned.preferences.max_pages
    assert "MAX_PAGES_REACHED" in planned.summary["limitations"]


def test_depth_zero_discovery_fetches_only_the_seed() -> None:
    """Depth 0 stops the frontier, so planning should fetch the homepage once."""
    fetcher = RecordingFetcher(travismathew_style_home_html())
    discovery = HtmlLinkDiscovery(fetcher.fetch)
    repository = _plan_run(max_pages=3, max_depth=0, discovery=discovery)
    planned = repository.run
    assert planned is not None
    assert fetcher.fetched == [TRAVISMATHEW_HOME]
    assert planned.coverage.pages_planned == 1


def test_broken_link_probes_scale_with_homepage_hrefs_not_page_budget() -> None:
    """One scanned page still issues one HTTP probe per discovered href."""
    home = TRAVISMATHEW_HOME
    links = tuple(
        f"https://www.travismathew.com/collections/mens-{index}"
        for index in range(SAME_ORIGIN_NAV_COUNT)
    )
    recorded: List[str] = []

    class RecordingLinkCheck:
        def check(self, source_url: str, target_url: str) -> LinkCheckResult:
            recorded.append(target_url)
            return LinkCheckResult(
                source_url=source_url,
                target_url=target_url,
                status_code=200,
                redirect_chain=(target_url,),
            )

    BrokenLinkAgentService(RecordingLinkCheck()).execute(
        AgentTask(
            run_id="run",
            tenant_id="tenant",
            agent_name=AgentKind.BROKEN_LINK,
            page_target=PageTarget(home, 0),
            scan_preferences=ScanPreferences(max_pages=3, max_depth=1),
            page_evidence=PageEvidenceRef(
                page_url=home,
                dom_summary="<html></html>",
                discovered_links=links,
            ),
        ),
    )
    assert len(recorded) == SAME_ORIGIN_NAV_COUNT
    assert len(recorded) > 3


@pytest.mark.network
@pytest.mark.skipif(
    os.environ.get("ORCA_LIVE_NETWORK") != "1",
    reason="Set ORCA_LIVE_NETWORK=1 to fetch travismathew.com once",
)
def test_live_travismathew_home_predicts_discovery_fanout_beyond_single_digits() -> None:
    """One live homepage fetch: depth 1 would crawl the whole same-origin nav."""
    from urllib.request import Request, urlopen

    seed = TRAVISMATHEW_HOME
    request = Request(seed, headers={"User-Agent": "orca-link-discovery/1.0"})
    with urlopen(request, timeout=15) as response:  # noqa: S310
        html = response.read(500000).decode("utf-8", errors="replace")

    links = HtmlLinkDiscovery(lambda _url, _budget: html).discover(seed)
    same_origin = [link.url for link in links if _origin(link.url) == _origin(seed)]
    predicted_depth_one_fetches = 1 + min(
        len(same_origin),
        MAX_DISCOVERED_URLS - 1,
    )
    assert len(same_origin) > 9
    assert predicted_depth_one_fetches > 9
    assert predicted_depth_one_fetches > 3
