"""Settings for crawl planning: identity, document limits, and time budget."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping

from config.loading import read_int
from domain.exceptions.errors import ValidationError


_USER_AGENT = re.compile(r"[A-Za-z_-]+(/[!-~]+)?")


@dataclass(frozen=True)
class CrawlDiscoverySettings:
    """Crawler identity and document limits."""

    user_agent: str
    robots_max_bytes: int
    robots_max_rules: int
    sitemap_max_bytes: int
    sitemap_max_documents: int
    sitemap_max_depth: int
    sitemap_max_urls: int
    sitemap_timeout_seconds: int
    planning_timeout_seconds: int

    @classmethod
    def load(
        cls,
        env: Mapping[str, str],
        config: Mapping[str, Any],
    ) -> "CrawlDiscoverySettings":
        """Load from JSON config with environment overrides, then validate."""

        def _int(name: str, fallback: int) -> int:
            return read_int(env, name.upper(), config.get(name, fallback))

        settings = cls(
            user_agent=env.get(
                "CRAWLER_USER_AGENT",
                str(config.get("crawler_user_agent", "orca-link-discovery/1.0")),
            ),
            robots_max_bytes=_int("robots_max_bytes", 512_000),
            robots_max_rules=_int("robots_max_rules", 2_000),
            sitemap_max_bytes=_int("sitemap_max_bytes", 5_242_880),
            sitemap_max_documents=_int("sitemap_max_documents", 20),
            sitemap_max_depth=_int("sitemap_max_depth", 2),
            sitemap_max_urls=_int("sitemap_max_urls", 200),
            sitemap_timeout_seconds=_int("sitemap_timeout_seconds", 60),
            planning_timeout_seconds=_int("planning_timeout_seconds", 300),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Fail startup on an unusable agent name or limit."""
        if not _USER_AGENT.fullmatch(self.user_agent):
            raise ValidationError(
                "CRAWLER_USER_AGENT must be a product token such as name/1.0",
            )
        for name in (
            "robots_max_bytes",
            "robots_max_rules",
            "sitemap_max_bytes",
            "sitemap_max_urls",
            "sitemap_timeout_seconds",
            "planning_timeout_seconds",
        ):
            if getattr(self, name) < 1:
                raise ValidationError(f"{name.upper()} must be >= 1")
        for name in ("sitemap_max_documents", "sitemap_max_depth"):
            if getattr(self, name) < 0:
                raise ValidationError(f"{name.upper()} must be >= 0")
