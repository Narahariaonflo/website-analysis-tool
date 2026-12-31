"""Combine robots.txt rules and sitemap candidates for crawl planning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Tuple

from application.discovery import limitations
from application.discovery.robots_loader import RobotsLoader
from application.discovery.sitemap_collector import SitemapCollector


@dataclass(frozen=True)
class SiteDiscoveryResult:
    """What planning may crawl and which extra URLs it may consider."""

    allows: Callable[[str], bool]
    sitemap_urls: Tuple[str, ...] = ()
    limitations: Tuple[str, ...] = ()


class SiteDiscoveryService:
    """Read robots.txt first, then only the sitemaps it permits."""

    def __init__(
        self,
        robots_loader: RobotsLoader,
        sitemap_collector: SitemapCollector,
    ) -> None:
        """Store both readers."""
        self._robots_loader = robots_loader
        self._sitemap_collector = sitemap_collector

    def discover(self, seed_url: str, include_sitemaps: bool) -> SiteDiscoveryResult:
        """Return the crawl predicate, sitemap candidates, and limitations.

        ``seed_url`` must already be normalized. When robots.txt cannot be
        retrieved, only the submitted seed is crawlable and nothing is expanded.
        """
        robots = self._robots_loader.load(seed_url)
        if not robots.reachable:
            return SiteDiscoveryResult(
                allows=lambda url: url == seed_url,
                limitations=robots.limitations,
            )
        if not robots.rules.allows(seed_url):
            return SiteDiscoveryResult(
                allows=robots.rules.allows,
                limitations=robots.limitations
                + (limitations.ROBOTS_TXT_DISALLOWS_SEED,),
            )
        if not include_sitemaps:
            return SiteDiscoveryResult(
                allows=robots.rules.allows,
                limitations=robots.limitations,
            )
        sitemaps = self._sitemap_collector.collect(
            seed_url,
            robots.rules.sitemaps,
            robots.rules.allows,
        )
        return SiteDiscoveryResult(
            allows=robots.rules.allows,
            sitemap_urls=sitemaps.urls,
            limitations=robots.limitations + sitemaps.limitations,
        )
