"""Plan an accepted and validated analysis run under crawl guardrails."""

from __future__ import annotations

import time
from typing import Dict, List, Tuple
from urllib.parse import urlsplit

from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.crawl_planner import CrawlPlannerService
from application.orchestration.discovery_batch_processor import DiscoveryBatchProcessor
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import RunState
from ports.outbound.logger import StructuredLoggerPort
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
    ) -> None:
        """Store planning dependencies."""
        self._repository = repository
        self._crawl_planner = crawl_planner
        self._discovery_batch_processor = discovery_batch_processor
        self._candidate_sanitizer = candidate_sanitizer
        self._logger = logger
        self._max_discovered_urls = max_discovered_urls
        self._page_analysis_batch_size = page_analysis_batch_size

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
        discoveries = self._discover(
            self._crawl_planner.normalize_url(run.target_url.value),
            run.preferences.max_depth,
        )
        discovery_ms = int((time.perf_counter() - started) * 1000)
        plan = self._crawl_planner.build_queue(
            run.target_url.value,
            run.preferences,
            discoveries,
        )
        run.add_pages(list(plan.pages))
        run.coverage = plan.coverage
        limitations = list(run.summary.get("limitations", []))
        for limitation in plan.limitations:
            if limitation not in limitations:
                limitations.append(limitation)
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
    ) -> Dict[str, Tuple[DiscoveredLink, ...]]:
        """Fetch same-origin neighborhoods needed for bounded planning."""
        origin = self._origin(seed_url)
        discoveries: Dict[str, Tuple[DiscoveredLink, ...]] = {}
        frontier: List[Tuple[str, int]] = [(seed_url, 0)]
        seen = {seed_url}
        while frontier and len(seen) <= self._max_discovered_urls:
            current_depth = frontier[0][1]
            batch: List[Tuple[str, int]] = []
            while frontier and frontier[0][1] == current_depth:
                batch.append(frontier.pop(0))
            results = self._discovery_batch_processor.fetch_batch(
                tuple(page_url for page_url, _depth in batch),
            )
            for (page_url, depth), result in zip(batch, results):
                if result.error is not None:
                    self._logger.warning(
                        "analysis_run.discovery_page_failed",
                        {
                            "page_url": page_url,
                            "error_type": type(result.error).__name__,
                        },
                    )
                links = tuple(
                    DiscoveredLink(
                        url=self._crawl_planner.normalize_url(link.url),
                        robots_allowed=link.robots_allowed,
                    )
                    for link in result.links
                )
                discoveries[page_url] = links
                if depth >= max_depth:
                    continue
                for link in links:
                    if link.url in seen or self._origin(link.url) != origin:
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

    @staticmethod
    def _origin(url: str) -> Tuple[str, str, int]:
        """Return normalized scheme, host, and effective port."""
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        return (
            scheme,
            (parts.hostname or "").lower(),
            parts.port or (443 if scheme == "https" else 80),
        )
