"""Href resolution keeps usable links and bounds the unusable ones."""

from __future__ import annotations

from domain.services.link_resolution import (
    MAX_MALFORMED_HREF_CHARS,
    MAX_MALFORMED_LINKS_PER_PAGE,
    resolve_links,
)


_PAGE = "https://example.com/dir/page"


def test_relative_absolute_and_non_web_hrefs() -> None:
    """Only HTTP(S) targets are returned, once each."""
    result = resolve_links(
        _PAGE,
        ["a", " /b ", "a", "mailto:x@example.com", "javascript:void(0)"],
    )

    assert result.links == ("https://example.com/dir/a", "https://example.com/b")
    assert result.malformed == ()


def test_each_way_a_web_url_can_be_unusable() -> None:
    """Bad brackets, ports, and missing hosts are all reported."""
    hrefs = [
        "http://[broken/",
        "http://example.com:99999/",
        "http://example.com:port/",
        "http:///path",
    ]

    result = resolve_links(_PAGE, hrefs)

    assert result.links == ()
    assert result.malformed == tuple(hrefs)


def test_malformed_hrefs_are_redacted_flattened_and_bounded() -> None:
    """Page text copied into reports cannot carry credentials or grow freely."""
    secret = resolve_links(_PAGE, ["http://user:hunter2@[bad/\n# heading"])
    many = resolve_links(
        _PAGE,
        [f"http://[{index}/" + "x" * 500 for index in range(100)],
    )

    assert secret.malformed == ("http://[REDACTED]@[bad/ # heading",)
    assert len(many.malformed) == MAX_MALFORMED_LINKS_PER_PAGE
    assert {len(href) for href in many.malformed} == {MAX_MALFORMED_HREF_CHARS}
