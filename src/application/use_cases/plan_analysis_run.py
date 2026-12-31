"""Plan an accepted and validated analysis run under crawl guardrails."""

from __future__ import annotations

import time
from typing import Callable, Dict, List, Set, Tuple

from application.discovery import limitations as discovery_limitations
from application.performance.lighthouse_sampling import select_lighthouse_pages
from application.performance_limitations import PAGES_OMITTED_PREFIX
from application.discovery.site_discovery import (
    SiteDiscoveryResult,
    SiteDiscoveryService,
)
from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.crawl_planner import CrawlPlannerService
from application.orchestration.discovery_batch_processor import DiscoveryBatchProcessor
from application.orchestration.url_origin import url_origin
from application.resilience.deadline import Deadline, DeadlineExceededError
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import AgentKind, RunState
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.policy import TargetPolicyPort
from ports.outbound.repository import ScanRepositoryPort
from ports.outbound.results import DiscoveredLink


class PlanAnalysisRun:
    """Discover candidates and persist a bounded crawl plan."""

    def __init__(
        self,
        repository: ScanRepositoryPort,
        crawl_planner: CrawlPlannerService,
        discovery_batch_processor: DiscoveryBatchProcessor,
        candidate_sanitizer: CandidateUrlSanitizer,
        logger: StructuredLoggerPort,
        max_discovered_urls: int,
        page_analysis_batch_size: int,
        site_discovery: SiteDiscoveryService,
        planning_timeout_seconds: int,
        planning_policy: Callable[[Deadline], TargetPolicyPort],
        max_lighthouse_pages_per_run: int,
    ) -> None:
        """Store planning dependencies."""
        self._repository = repository
        self._crawl_planner = crawl_planner
        self._discovery_batch_processor = discovery_batch_processor
        self._candidate_sanitizer = candidate_sanitizer
        self._logger = logger
        self._max_discovered_urls = max_discovered_urls
        self._page_analysis_batch_size = page_analysis_batch_size
        self._site_discovery = site_discovery
        self._planning_timeout_seconds = planning_timeout_seconds
        self._planning_policy = planning_policy
        self._max_lighthouse_pages = max_lighthouse_pages_per_run

    def execute(self, tenant_id: str, run_id: str) -> None:
        """Plan pages for a run already in PLANNING state."""
        run = self._repository.get_run(tenant_id, run_id)
        if run is None:
            raise ValidationError("run_id not found")
        if run.state is not RunState.PLANNING:
            raise ValidationError("run must be in PLANNING state")
        if run.pages:
            return

        started = time.perf_counter()
        deadline = Deadline(self._planning_timeout_seconds)
        seed_url = self._crawl_planner.normalize_url(run.target_url.value)
        policy = self._planning_policy(deadline)
        # Every planned page shares the seed's host, so resolve it while there
        # is still time; discovery may use up the whole deadline.
        policy.evaluate(seed_url)
        site = self._site_discovery.discover(
            seed_url,
            include_sitemaps=run.preferences.max_depth > 0,
            submitted_url=run.target_url.value,
            deadline=deadline,
        )
        refused: Set[str] = set()
        cut: Set[str] = set()
        discoveries = self._discover(
            seed_url, run.preferences.max_depth, site, refused, deadline, cut
        )
        # The seed's own spelling was already judged by site discovery.
        refused.discard(seed_url)
        discovery_ms = int((time.perf_counter() - started) * 1000)
        plan = self._crawl_planner.build_queue(
            run.target_url.value,
            run.preferences,
            discoveries,
            lambda url: url not in refused and site.allows(url),
            site.sitemap_urls,
            target_policy=policy,
        )
        if not plan.pages and deadline.expired():
            cut.add(discovery_limitations.PLANNING_TIMEOUT)
        run.add_pages(list(plan.pages))
        run.coverage = plan.coverage
        limitations = list(run.summary.get("limitations", []))
        for limitation in site.limitations + tuple(cut) + plan.limitations:
            if limitation not in limitations:
                limitations.append(limitation)
        if discovery_limitations.PLANNING_TIMEOUT in limitations:
            self._logger.warning(
                "analysis_run.planning_timeout",
                {
                    "tenant_id": run.tenant_id,
                    "scan_run_id": run.run_id,
                    "planning_timeout_seconds": self._planning_timeout_seconds,
                },
            )
        if AgentKind.PERFORMANCE in run.preferences.enabled_agents:
            measured, omitted = select_lighthouse_pages(
                seed_url,
                [page.url for page in plan.pages],
                self._max_lighthouse_pages,
            )
            run.summary["lighthouse_measured_urls"] = list(measured)
            if omitted:
                limitations.append(f"{PAGES_OMITTED_PREFIX}{omitted}")
        run.summary["limitations"] = limitations
        run.summary["discovery_duration_ms"] = discovery_ms
        self._repository.save_run(run)
        self._logger.info(
            "analysis_run.planned",
            {
                "tenant_id": run.tenant_id,
                "scan_run_id": run.run_id,
                "state": run.state.value,
                "pages_planned": plan.coverage.pages_planned,
                "page_analysis_batch_size": self._page_analysis_batch_size,
            },
        )

    def _discover(
        self,
        seed_url: str,
        max_depth: int,
        site: SiteDiscoveryResult,
        refused: Set[str],
        deadline: Deadline,
        cut: Set[str],
    ) -> Dict[str, Tuple[DiscoveredLink, ...]]:
        """Fetch same-origin neighborhoods needed for bounded planning.

        ``cut`` receives the timeout limitation when the deadline drops links
        that could have added pages; links of max-depth pages never do.
        """
        if not site.allows(seed_url):
            return {}
        origin = url_origin(seed_url)
        discoveries: Dict[str, Tuple[DiscoveredLink, ...]] = {}
        frontier: List[Tuple[str, int]] = [(seed_url, 0)]
        seen = {seed_url}
        while frontier and len(seen) <= self._max_discovered_urls:
            current_depth = frontier[0][1]
            batch: List[Tuple[str, int]] = []
            while frontier and frontier[0][1] == current_depth:
                batch.append(frontier.pop(0))
            if deadline.expired():
                if current_depth < max_depth:
                    cut.add(discovery_limitations.PLANNING_TIMEOUT)
                break
            results = self._discovery_batch_processor.fetch_batch(
                tuple(page_url for page_url, _depth in batch),
                deadline,
            )
            for (page_url, depth), result in zip(batch, results):
                if depth < max_depth and isinstance(
                    result.error, DeadlineExceededError
                ):
                    cut.add(discovery_limitations.PLANNING_TIMEOUT)
                if result.error is not None:
                    self._logger.warning(
                        "analysis_run.discovery_page_failed",
                        {
                            "page_url": page_url,
                            "error_type": type(result.error).__name__,
                        },
                    )
                links = self._normalize_links(result.links, site, refused)
                discoveries[page_url] = links
                if depth >= max_depth:
                    continue
                for link in links:
                    if link.url in seen or url_origin(link.url) != origin:
                        continue
                    if link.url in refused or not site.allows(link.url):
                        continue
                    reason = self._candidate_sanitizer.skip_reason(
                        link.url,
                        is_seed=False,
                    )
                    if reason is not None:
                        self._logger.warning(
                            "analysis_run.candidate_skipped",
                            {
                                "page_url": link.url,
                                "reason": reason,
                            },
                        )
                        continue
                    if len(seen) >= self._max_discovered_urls:
                        break
                    seen.add(link.url)
                    frontier.append((link.url, depth + 1))
        return discoveries

    def _normalize_links(
        self,
        links: Tuple[DiscoveredLink, ...],
        site: SiteDiscoveryResult,
        refused: Set[str],
    ) -> Tuple[DiscoveredLink, ...]:
        """Normalize hrefs, dropping unparseable ones.

        ``refused`` collects URLs whose spelling on the page is disallowed, since
        normalizing re-orders and re-encodes the query.
        """
        normalized: List[DiscoveredLink] = []
        for link in links:
            try:
                url = self._crawl_planner.normalize_url(link.url)
                url_origin(url)
            except ValueError:
                self._logger.warning(
                    "analysis_run.candidate_skipped",
                    {"page_url": link.url, "reason": "MALFORMED_URL"},
                )
                continue
            if url != link.url and not site.allows_written(link.url):
                refused.add(url)
            normalized.append(
                DiscoveredLink(url=url, robots_allowed=link.robots_allowed),
            )
        return tuple(normalized)
