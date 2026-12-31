"""robots.txt discovery over the real fetcher and Target Policy."""

from __future__ import annotations

import pytest

from application.discovery import limitations
from tests.support.discovery_harness import discover, set_robots
from tests.support.recording_logger import RecordingLogger


def test_missing_robots_and_sitemap_is_not_a_limitation(bare_sites) -> None:
    """Absent files restrict nothing and report nothing."""
    public, internal = bare_sites
    result = discover(public, internal)
    assert result.allows(f"{public.origin}/anything")
    assert result.sitemap_urls == ()
    assert result.limitations == ()
    assert public.hits == ["/robots.txt", "/sitemap.xml"]
    assert set(public.agents) == {"orca-link-discovery/1.0"}


def test_disallow_rules_apply_to_the_configured_agent(bare_sites) -> None:
    """The configured user agent selects the group and is sent on the wire."""
    public, internal = bare_sites
    set_robots(public, "User-agent: *\nDisallow: /\nUser-agent: auditbot\nDisallow: /private\n")
    result = discover(public, internal, crawler_user_agent="auditbot/2.0")
    assert result.allows(f"{public.origin}/page")
    assert not result.allows(f"{public.origin}/private/x")
    assert set(public.agents) == {"auditbot/2.0"}


def test_disallowed_seed_fetches_no_sitemap(bare_sites) -> None:
    """A site that disallows the submitted URL is left alone."""
    public, internal = bare_sites
    set_robots(public, "User-agent: *\nDisallow: /\n")
    result = discover(public, internal)
    assert result.limitations == (limitations.ROBOTS_TXT_DISALLOWS_SEED,)
    assert public.hits == ["/robots.txt"]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_unreachable_robots_is_retried_then_limits_crawl_to_the_seed(
    bare_sites,
    status: int,
) -> None:
    """Server errors are retried and never read as permission to crawl."""
    public, internal = bare_sites
    public.statuses["/robots.txt"] = status
    logger = RecordingLogger()
    result = discover(public, internal, logger)
    assert result.limitations == (limitations.ROBOTS_TXT_UNREACHABLE,)
    assert result.allows(f"{public.origin}/")
    assert not result.allows(f"{public.origin}/other")
    assert public.hits == ["/robots.txt"] * 3


def test_robots_redirect_to_private_address_is_not_followed(bare_sites) -> None:
    """Target Policy applies to every robots.txt redirect hop."""
    public, internal = bare_sites
    public.redirects["/robots.txt"] = f"{internal.origin}/secret"
    result = discover(public, internal)
    assert result.limitations == (limitations.ROBOTS_TXT_BLOCKED,)
    assert internal.hits == []


def test_truncated_robots_drops_the_partial_line(bare_sites) -> None:
    """A cut rule must not turn into a broader one."""
    public, internal = bare_sites
    text = "User-agent: *\nDisallow: /a\nDisallow: /private\n"
    set_robots(public, text)
    result = discover(public, internal, robots_max_bytes=len(text) - 8)
    assert limitations.ROBOTS_TXT_TRUNCATED in result.limitations
    assert not result.allows(f"{public.origin}/a")
    assert result.allows(f"{public.origin}/private")
    assert result.allows(f"{public.origin}/page")
