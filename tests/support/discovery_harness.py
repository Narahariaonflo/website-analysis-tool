"""Run real robots.txt and sitemap discovery against recording local sites."""

from __future__ import annotations

from typing import Any, Optional

from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.http_document_fetcher import HttpDocumentFetcher
from application.discovery.site_discovery import SiteDiscoveryResult
from bootstrap.site_discovery import build_site_discovery
from config.discovery_settings import CrawlDiscoverySettings
from domain.value_objects.operational import RetryPolicy
from tests.support.recording_logger import RecordingLogger
from tests.support.ssrf_sites import Site, loopback_policy


RETRIES = RetryPolicy(max_retries=2, base_delay_ms=1, max_delay_ms=1, jitter_ratio=0.0)


def set_robots(site: Site, text: str) -> None:
    site.pages["/robots.txt"] = text
    site.statuses.pop("/robots.txt", None)


def set_sitemap(site: Site, path: str, *locations: str, index: bool = False) -> None:
    root, entry = ("sitemapindex", "sitemap") if index else ("urlset", "url")
    items = "".join(f"<{entry}><loc>{loc}</loc></{entry}>" for loc in locations)
    site.pages[path] = f"<{root}>{items}</{root}>"
    site.statuses.pop(path, None)


def discover(
    public: Site,
    internal: Site,
    logger: Optional[RecordingLogger] = None,
    include_sitemaps: bool = True,
    **overrides: Any,
) -> SiteDiscoveryResult:
    policy = loopback_policy(internal.port)
    settings = CrawlDiscoverySettings.load({}, overrides)
    fetcher = HttpDocumentFetcher(
        ConnectionGuard(policy),
        settings.user_agent,
        timeout_seconds=2,
        max_redirects=3,
    )
    service = build_site_discovery(
        settings,
        fetcher,
        RETRIES,
        lambda url: url,
        logger or RecordingLogger(),
    )
    return service.discover(f"{public.origin}/", include_sitemaps)
