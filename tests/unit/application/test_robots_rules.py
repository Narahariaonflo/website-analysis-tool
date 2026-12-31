"""RFC 9309 group selection and path matching."""

from __future__ import annotations

import pytest

from application.discovery.robots_rules import RobotsRules


AGENT = "orca-link-discovery/1.0"


def _url(path: str) -> str:
    return f"https://example.com{path}"


def _allows(robots: str, path: str) -> bool:
    return RobotsRules.parse(robots, AGENT).allows(_url(path))


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("/", True),
        ("/private", False),
        ("/private/page", False),
        ("/private/open/page", True),
        ("/public", True),
    ],
)
def test_longest_match_wins(path: str, allowed: bool) -> None:
    """A longer Allow carves a hole in a Disallow."""
    robots = "User-agent: *\nDisallow: /private\nAllow: /private/open/\n"
    assert _allows(robots, path) is allowed


def test_allow_wins_an_equal_length_tie() -> None:
    """The least restrictive rule applies on a tie."""
    robots = "User-agent: *\nDisallow: /page\nAllow: /page\n"
    assert _allows(robots, "/page")


def test_named_group_replaces_the_wildcard_group() -> None:
    """Only the group naming our product token applies, case-insensitively."""
    robots = (
        "User-agent: *\nDisallow: /\n\n"
        "User-agent: ORCA-Link-Discovery\nDisallow: /tmp\n"
    )
    assert _allows(robots, "/page")
    assert not _allows(robots, "/tmp/x")


def test_named_group_with_empty_disallow_allows_everything() -> None:
    """An empty Disallow for our agent must not fall back to ``*``."""
    robots = "User-agent: *\nDisallow: /\nUser-agent: orca-link-discovery\nDisallow:\n"
    assert _allows(robots, "/anything")


def test_stacked_agents_and_repeated_groups_are_merged() -> None:
    """Consecutive agent lines share rules; repeated groups accumulate."""
    robots = (
        "User-agent: other\nUser-agent: orca-link-discovery\n"
        "Crawl-delay: 5\nDisallow: /a\n"
        "Sitemap: https://example.com/s.xml\n"
        "User-agent: orca-link-discovery\nDisallow: /b # comment\n"
    )
    assert not _allows(robots, "/a")
    assert not _allows(robots, "/b")
    assert _allows(robots, "/c")


def test_other_agents_rules_are_ignored() -> None:
    """Without a matching or wildcard group everything is allowed."""
    assert _allows("User-agent: googlebot\nDisallow: /\n", "/page")


@pytest.mark.parametrize(
    ("pattern", "path", "allowed"),
    [
        ("/*.php$", "/a/index.php", False),
        ("/*.php$", "/a/index.php?x=1", True),
        ("/*?sort=", "/list?sort=price", False),
        ("/a*b*c", "/a--b--c--", False),
        ("/a*b*c", "/a--c", True),
        ("/exact$", "/exact", False),
        ("/exact$", "/exact/more", True),
        ("/caf\u00e9", "/caf%C3%A9", False),
        ("/%7Ejoe", "/~joe", False),
    ],
)
def test_wildcards_anchors_and_encoding(pattern: str, path: str, allowed: bool) -> None:
    """``*``, ``$``, and percent-encoding follow RFC 9309."""
    assert _allows(f"User-agent: *\nDisallow: {pattern}\n", path) is allowed


def test_robots_txt_itself_is_always_allowed_and_sitemaps_are_unique() -> None:
    """Sitemap directives are global and deduplicated."""
    rules = RobotsRules.parse(
        "\ufeffSitemap: https://example.com/s.xml\nUser-agent: *\nDisallow: /\n"
        "sitemap: https://example.com/s.xml\n",
        AGENT,
    )
    assert rules.allows(_url("/robots.txt"))
    assert rules.sitemaps == ("https://example.com/s.xml",)


@pytest.mark.parametrize("junk", ["", "<html><body>nope</body></html>", ":::\n\x00"])
def test_non_robots_content_allows_everything(junk: str) -> None:
    """A catch-all HTML page served as robots.txt has no rules."""
    assert _allows(junk, "/page")


def test_wildcard_runs_are_collapsed() -> None:
    """A long run of ``*`` must not cost time on every URL."""
    rules = RobotsRules.parse(
        "User-agent: *\nDisallow: /a" + "*" * 100_000 + "b\n",
        AGENT,
    )
    assert rules.rules == ((False, "/a*b"),)
    assert not rules.allows(_url("/a-b"))
