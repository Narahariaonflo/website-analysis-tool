"""Combine robots.txt rules and sitemap candidates for crawl planning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from application.discovery import limitations
from application.discovery.robots_loader import RobotsLoader
from application.discovery.sitemap_collector import SitemapCollector
from application.resilience.deadline import Deadline


@dataclass(frozen=True)
class SiteDiscoveryResult:
    """What planning may crawl and which extra URLs it may consider."""

    allows: Callable[[str], bool]
    # For a URL as the page spelled it, before the planner normalizes it.
    allows_written: Callable[[str], bool] = lambda _url: True
    sitemap_urls: Tuple[str, ...] = ()
    limitations: Tuple[str, ...] = ()


class SiteDiscoveryService:
    """Read robots.txt first, then only the sitemaps it permits."""

    def __init__(
        self,
        robots_loader: RobotsLoader,
        sitemap_collector: SitemapCollector,
        written_url: Callable[[str], str] = lambda url: url,
    ) -> None:
        """Store both readers and how a URL is matched as written."""
        self._robots_loader = robots_loader
        self._sitemap_collector = sitemap_collector
        self._written_url = written_url

    def discover(
        self,
        seed_url: str,
        include_sitemaps: bool,
        submitted_url: str = "",
        deadline: Optional[Deadline] = None,
    ) -> SiteDiscoveryResult:
        """Return the crawl predicate, sitemap candidates, and limitations.

        ``seed_url`` must already be normalized; ``submitted_url`` is the same
        URL as the requester wrote it. When robots.txt cannot be retrieved, only
        the submitted seed is crawlable and nothing is expanded.
        """
        robots = self._robots_loader.load(seed_url, deadline)
        if not robots.reachable:
            return SiteDiscoveryResult(
                allows=lambda url: url == seed_url,
                limitations=robots.limitations,
            )
        def _allows_written(url: str) -> bool:
            return robots.rules.allows(self._written_url(url))

        seed_allowed = robots.rules.allows(seed_url)
        if not (seed_allowed and _allows_written(submitted_url or seed_url)):
            return SiteDiscoveryResult(
                allows=lambda url: url != seed_url and robots.rules.allows(url),
                allows_written=_allows_written,
                limitations=robots.limitations
                + (limitations.ROBOTS_TXT_DISALLOWS_SEED,),
            )
        if not include_sitemaps:
            return SiteDiscoveryResult(
                allows=robots.rules.allows,
                allows_written=_allows_written,
                limitations=robots.limitations,
            )
        sitemaps = self._sitemap_collector.collect(
            seed_url,
            robots.rules.sitemaps,
            robots.rules.allows,
            _allows_written,
            deadline,
        )
        return SiteDiscoveryResult(
            allows=robots.rules.allows,
            allows_written=_allows_written,
            sitemap_urls=sitemaps.urls,
            limitations=robots.limitations + sitemaps.limitations,
        )
