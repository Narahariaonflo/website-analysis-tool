"""Compose outbound adapters so they all share one connection-time guard."""

from __future__ import annotations

from dataclasses import dataclass

from adapters.outbound.browser.navigation_guard import NavigationGuard
from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.egress_proxy import EgressProxy
from adapters.outbound.network.http_document_fetcher import HttpDocumentFetcher
from adapters.outbound.network.http_html_fetcher import HttpHtmlFetcher
from adapters.outbound.network.http_link_check import HttpLinkCheckAdapter
from adapters.outbound.network.safe_http import SafeHttpOpener
from adapters.outbound.network.simple_header_probe import SimpleHeaderProbeAdapter
from config.settings import Settings
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.policy import TargetPolicyPort


@dataclass(frozen=True)
class OutboundNetwork:
    """Every adapter that connects to a scanned site."""

    html_fetcher: HttpHtmlFetcher
    header_probe: SimpleHeaderProbeAdapter
    link_check: HttpLinkCheckAdapter
    navigation_guard: NavigationGuard
    document_fetcher: HttpDocumentFetcher


def build_outbound_network(
    settings: Settings,
    target_policy: TargetPolicyPort,
    logger: StructuredLoggerPort,
) -> OutboundNetwork:
    """Wire HTTP adapters and the browser guard from validated settings."""
    guard = ConnectionGuard(target_policy, logger)
    following_opener = SafeHttpOpener(guard, settings.max_redirects_per_navigation)
    return OutboundNetwork(
        html_fetcher=HttpHtmlFetcher(
            target_policy=target_policy,
            timeout_seconds=settings.http_probe_timeout_seconds,
            max_bytes=settings.max_html_fetch_bytes,
            guard=guard,
            user_agent=settings.crawl_discovery.user_agent,
            max_redirects=settings.max_redirects_per_navigation,
        ),
        header_probe=SimpleHeaderProbeAdapter(
            target_policy=target_policy,
            timeout_seconds=settings.http_probe_timeout_seconds,
            opener=following_opener,
        ),
        link_check=HttpLinkCheckAdapter(
            target_policy=target_policy,
            timeout_seconds=settings.http_probe_timeout_seconds,
            max_redirects=settings.max_redirects_per_navigation,
            opener=SafeHttpOpener(guard),
        ),
        navigation_guard=NavigationGuard(
            guard=guard,
            proxy=EgressProxy(guard, settings.page_navigation_timeout_seconds),
            max_redirects=settings.max_redirects_per_navigation,
        ),
        document_fetcher=HttpDocumentFetcher(
            guard=guard,
            user_agent=settings.crawl_discovery.user_agent,
            timeout_seconds=settings.http_probe_timeout_seconds,
            max_redirects=settings.max_redirects_per_navigation,
        ),
    )
