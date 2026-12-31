"""Hostile robots.txt and sitemap bodies stay cheap and honoured."""

from __future__ import annotations

import tracemalloc
from typing import Callable, List

import pytest

from application.discovery import limitations
from application.discovery.robots_loader import RobotsLoader
from application.discovery.robots_rules import RobotsRules
from application.discovery.sitemap_collector import SitemapCollector, SitemapLimits
from application.discovery.sitemap_parser import parse_sitemap
from ports.outbound.document_fetch import FetchedDocument
from tests.support.recording_logger import RecordingLogger


AGENT = "orca-link-discovery/1.0"


class _StaticFetcher:
    """Return one prepared document for every request."""

    def __init__(self, body: bytes, truncated: bool = False) -> None:
        self._body = body
        self._truncated = truncated

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
        caller_budget: object = None,
    ) -> FetchedDocument:
        return FetchedDocument(url, 200, self._body, self._truncated)


def test_repeated_agent_lines_do_not_multiply_rules() -> None:
    """Agents times rules must not be materialised."""
    robots = "User-agent: *\n" * 500 + "Disallow: /a\n" * 500
    assert RobotsRules.parse(robots, AGENT).rules == ((False, "/a"),)


def test_rule_count_is_capped_and_reported() -> None:
    """Rules beyond the ceiling are dropped with a limitation."""
    body = b"User-agent: *\nDisallow: /a\nDisallow: /b\nDisallow: /c\n"
    outcome = RobotsLoader(
        _StaticFetcher(body), AGENT, 1_000, RecordingLogger(), max_rules=2
    ).load("https://example.com/")

    assert outcome.rules.rules == ((False, "/a"), (False, "/b"))
    assert outcome.limitations == (limitations.ROBOTS_TXT_TRUNCATED,)


def test_truncated_file_with_cr_line_endings_keeps_its_rules() -> None:
    """A CR-only file must not be emptied by truncation."""
    body = b"User-agent: *\rDisallow: /private\rDisallow: /cut-of"
    outcome = RobotsLoader(
        _StaticFetcher(body, truncated=True), AGENT, 1_000, RecordingLogger()
    ).load("https://example.com/")

    assert not outcome.rules.allows("https://example.com/private")
    assert outcome.rules.allows("https://example.com/other")


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        ("/private", "/x/../private"),
        ("/private", "/x/%2e%2E/private"),
        ("/private", "/./private"),
        ("/f-%24", "/f-$"),
        ("/f-%2A", "/f-*"),
        ("/a$b", "/a$b"),
    ],
)
def test_equivalent_spellings_of_a_disallowed_path(pattern: str, path: str) -> None:
    """Dot segments and literal ``*``/``$`` do not slip past a rule."""
    rules = RobotsRules.parse(f"User-agent: *\nDisallow: {pattern}\n", AGENT)
    assert not rules.allows(f"https://example.com{path}")


def test_over_long_urls_are_not_matched_or_crawled() -> None:
    """Rule matching work is bounded per URL; no rules means no restriction."""
    url = "https://example.com/" + "a" * 10_000
    assert not RobotsRules.parse("User-agent: *\nDisallow: /x\n", AGENT).allows(url)
    assert RobotsRules.parse("", AGENT).allows(url)


def test_long_namespace_does_not_multiply_memory() -> None:
    """The namespace URI must not be copied into every element name."""
    body = (
        '<urlset xmlns="' + "n" * 100_000 + '">'
        + "".join(f"<t{index}/>" for index in range(1_000))
        + "<url><loc>https://example.com/a</loc></url></urlset>"
    ).encode()

    tracemalloc.start()
    try:
        document = parse_sitemap(body, 1_000_000)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert document.locations == ("https://example.com/a",)
    assert peak < 5_000_000


def test_disallowed_index_entries_stop_at_the_sitemap_deadline() -> None:
    """Skipped entries cost matching time, so the deadline covers them too."""
    children = "".join(
        f"<sitemap><loc>https://example.com/x{index}</loc></sitemap>"
        for index in range(1_000)
    )
    now: List[float] = [0.0]

    def _allows(url: str) -> bool:
        now[0] += 1.0
        return "/x" not in url

    result = SitemapCollector(
        _StaticFetcher(f"<sitemapindex>{children}</sitemapindex>".encode()),
        SitemapLimits(5, 2, 200, 1_000_000, timeout_seconds=10),
        lambda url: url,
        RecordingLogger(),
        clock=lambda: now[0],
    ).collect("https://example.com/", (), _allows)

    assert now[0] < 30
    assert limitations.SITEMAP_LIMIT_REACHED in result.limitations
