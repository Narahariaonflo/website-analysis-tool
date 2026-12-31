"""Compose robots.txt and sitemap discovery."""

from __future__ import annotations

from typing import Callable

from application.discovery.retrying_document_fetcher import RetryingDocumentFetcher
from application.discovery.robots_loader import RobotsLoader
from application.discovery.site_discovery import SiteDiscoveryService
from application.discovery.sitemap_collector import SitemapCollector, SitemapLimits
from config.discovery_settings import CrawlDiscoverySettings
from domain.value_objects.operational import RetryPolicy
from ports.outbound.document_fetch import DocumentFetchPort
from ports.outbound.logger import StructuredLoggerPort


def build_site_discovery(
    settings: CrawlDiscoverySettings,
    fetcher: DocumentFetchPort,
    retry_policy: RetryPolicy,
    normalize_url: Callable[[str], str],
    logger: StructuredLoggerPort,
    written_url: Callable[[str], str] = lambda url: url,
) -> SiteDiscoveryService:
    """Wire both readers over one retrying fetcher."""
    retrying = RetryingDocumentFetcher(fetcher, retry_policy)
    return SiteDiscoveryService(
        robots_loader=RobotsLoader(
            fetcher=retrying,
            user_agent=settings.user_agent,
            max_bytes=settings.robots_max_bytes,
            logger=logger,
            max_rules=settings.robots_max_rules,
        ),
        sitemap_collector=SitemapCollector(
            fetcher=retrying,
            limits=SitemapLimits(
                max_documents=settings.sitemap_max_documents,
                max_depth=settings.sitemap_max_depth,
                max_urls=settings.sitemap_max_urls,
                max_bytes=settings.sitemap_max_bytes,
                timeout_seconds=settings.sitemap_timeout_seconds,
            ),
            normalize_url=normalize_url,
            logger=logger,
        ),
        written_url=written_url,
    )
