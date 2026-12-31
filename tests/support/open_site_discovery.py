"""Site discovery double for planning tests unrelated to robots or sitemaps."""

from __future__ import annotations

from application.discovery.site_discovery import SiteDiscoveryResult


class OpenSiteDiscovery:
    """Allow everything and add no sitemap candidates."""

    def discover(
        self,
        seed_url: str,
        include_sitemaps: bool,
        submitted_url: str = "",
        deadline: object = None,
    ) -> SiteDiscoveryResult:
        """Return an unrestricted result."""
        return SiteDiscoveryResult(allows=lambda _url: True)
