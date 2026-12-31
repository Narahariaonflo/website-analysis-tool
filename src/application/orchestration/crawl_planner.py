"""Deterministic bounded crawl planning."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import (
    Callable,
    Deque,
    FrozenSet,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlsplit, urlunsplit

from application.discovery.limitations import (
    ROBOTS_DISALLOWED_URLS_SKIPPED,
    SITEMAP_LIMIT_REACHED,
)
from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.url_origin import url_origin
from domain.entities.analysis_run import PageTarget
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences
from ports.outbound.policy import TargetPolicyPort
from ports.outbound.results import DiscoveredLink


@dataclass(frozen=True)
class CrawlPlan:
    """Stable planned pages plus explicit coverage metadata."""

    pages: Tuple[PageTarget, ...]
    coverage: CoverageStats
    limitations: Tuple[str, ...] = ()


class CrawlPlannerService:
    """Plan same-origin pages breadth-first under policy and hard limits."""

    def __init__(
        self,
        target_policy: TargetPolicyPort,
        max_discovered_urls: int,
        denied_path_prefixes: FrozenSet[str],
        tracking_query_parameters: FrozenSet[str],
        candidate_sanitizer: CandidateUrlSanitizer,
    ) -> None:
        """Store injected safety policy and crawl configuration."""
        self._target_policy = target_policy
        self._max_discovered_urls = max_discovered_urls
        self._denied_path_prefixes = denied_path_prefixes
        self._tracking_query_parameters = tracking_query_parameters
        self._candidate_sanitizer = candidate_sanitizer

    def build_queue(
        self,
        target_url: str,
        preferences: ScanPreferences,
        discoveries: Mapping[str, Sequence[DiscoveredLink]],
        robots_allows: Callable[[str], bool] = lambda _url: True,
        sitemap_urls: Sequence[str] = (),
        target_policy: Optional[TargetPolicyPort] = None,
    ) -> CrawlPlan:
        """Build a deterministic same-origin breadth-first crawl plan.

        Sitemap URLs are depth-1 leaves considered only once the link queue is
        empty, so they never displace linked pages. ``target_policy`` replaces
        the injected one, to bound its DNS lookups for this call.
        """
        policy = target_policy or self._target_policy
        seed = self.normalize_url(target_url)
        origin = url_origin(seed)
        pending: Deque[Tuple[str, int, str, bool]] = deque(
            [(seed, 0, "", True)],
        )
        listed: Deque[Tuple[str, int, str, bool]] = deque(
            (url, 1, seed, True)
            for url in (sitemap_urls if preferences.max_depth > 0 else ())
        )
        seen: set[str] = set()
        pages: list[PageTarget] = []
        eligible = 0
        limitations: set[str] = set()

        while (pending or listed) and len(seen) < self._max_discovered_urls:
            raw_url, depth, source_url, robots_allowed = (pending or listed).popleft()
            is_seed = not source_url
            try:
                normalized = self.normalize_url(raw_url)
            except ValueError:
                continue
            if normalized in seen:
                continue
            skip_reason = self._candidate_sanitizer.skip_reason(
                normalized,
                is_seed=is_seed,
            )
            if skip_reason is not None:
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            if not self._is_eligible(normalized, origin, robots_allowed, policy):
                continue
            if not robots_allows(normalized):
                limitations.add(ROBOTS_DISALLOWED_URLS_SKIPPED)
                continue

            eligible += 1
            if len(pages) >= preferences.max_pages:
                limitations.add("MAX_PAGES_REACHED")
                continue
            pages.append(
                PageTarget(
                    url=normalized,
                    depth=depth,
                    source_url=source_url or None,
                ),
            )
            if depth >= preferences.max_depth:
                if discoveries.get(normalized):
                    limitations.add("MAX_DEPTH_REACHED")
                continue
            for link in discoveries.get(normalized, ()):
                pending.append((link.url, depth + 1, normalized, link.robots_allowed))

        if pending:
            limitations.add("MAX_DISCOVERED_URLS_REACHED")
        if listed:
            limitations.add(SITEMAP_LIMIT_REACHED)
        coverage = CoverageStats(
            pages_discovered=len(seen),
            pages_eligible=eligible,
            pages_planned=len(pages),
            pages_scanned=0,
        )
        return CrawlPlan(
            pages=tuple(pages),
            coverage=coverage,
            limitations=tuple(sorted(limitations)),
        )

    def _is_eligible(
        self,
        url: str,
        origin: Tuple[str, str, int],
        robots_allowed: bool,
        policy: TargetPolicyPort,
    ) -> bool:
        """Apply robots, origin, path, and target-policy constraints."""
        try:
            candidate_origin = url_origin(url)
        except ValueError:
            return False
        if (
            not robots_allowed
            or candidate_origin[0] not in {"http", "https"}
            or candidate_origin != origin
        ):
            return False
        path = urlsplit(url).path.lower()
        if any(path.startswith(prefix) for prefix in self._denied_path_prefixes):
            return False
        return policy.evaluate(url).allowed

    def written_url(self, target_url: str) -> str:
        """Drop tracking parameters but keep the query's order and encoding."""
        address = target_url.split("#", 1)[0]
        base, marker, query = address.partition("?")
        kept = "&".join(
            pair
            for pair in query.split("&")
            if unquote_plus(pair.partition("=")[0]).lower()
            not in self._tracking_query_parameters
        )
        return f"{base}?{kept}" if marker and kept else base

    def normalize_url(self, target_url: str) -> str:
        """Normalize fragments, path, and configured tracking parameters."""
        parts = urlsplit(target_url)
        path = parts.path or "/"
        query = urlencode(
            sorted(
                (name, value)
                for name, value in parse_qsl(parts.query, keep_blank_values=True)
                if name.lower() not in self._tracking_query_parameters
            ),
        )
        return urlunsplit(
            (parts.scheme.lower(), parts.netloc.lower(), path, query, ""),
        )
