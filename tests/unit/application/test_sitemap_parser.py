"""Sitemap XML parsing and hostile-input limits."""

from __future__ import annotations

import gzip

import pytest

from application.discovery.sitemap_parser import (
    MalformedSitemapError,
    SitemapTooLargeError,
    parse_sitemap,
)


NAMESPACE = "http://www.sitemaps.org/schemas/sitemap/0.9"
URLSET = (
    f'<?xml version="1.0"?><urlset xmlns="{NAMESPACE}" '
    'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">'
    "<url><loc> https://example.com/a?x=1&amp;y=2 </loc>"
    "<image:image><image:loc>https://cdn.example/i.png</image:loc></image:image>"
    "</url><url><loc></loc></url></urlset>"
).encode()


def test_urlset_returns_only_page_locations() -> None:
    """Nested extension ``loc`` elements and blanks are ignored."""
    document = parse_sitemap(URLSET, 10_000)
    assert not document.is_index
    assert document.locations == ("https://example.com/a?x=1&y=2",)


def test_sitemap_index_is_identified() -> None:
    """Index children are returned as locations."""
    body = b"<sitemapindex><sitemap><loc>https://example.com/s.xml</loc></sitemap></sitemapindex>"
    document = parse_sitemap(body, 10_000)
    assert document.is_index
    assert document.locations == ("https://example.com/s.xml",)


def test_gzip_sitemap_is_decompressed() -> None:
    """``.xml.gz`` sitemaps parse like plain ones."""
    assert parse_sitemap(gzip.compress(URLSET), 10_000).locations


def test_gzip_expansion_is_bounded() -> None:
    """A small compressed body cannot expand past the limit."""
    with pytest.raises(SitemapTooLargeError):
        parse_sitemap(gzip.compress(b" " * 100_000), 1_000)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"<urlset><url><loc>https://example.com/",
        b"<html><body>Not a sitemap</body></html>",
        gzip.compress(URLSET)[:-8],
        b"\x1f\x8bgarbage",
        b'<?xml version="1.0" encoding="no-such-codec"?><urlset/>',
        b'<?xml version="1.0" encoding="shift_jis"?><urlset/>',
        b'<!DOCTYPE urlset [<!ENTITY a "aaaa">]><urlset><url><loc>&a;</loc></url></urlset>',
        '<!DOCTYPE urlset [<!ENTITY a "x">]><urlset/>'.encode("utf-16"),
    ],
)
def test_malformed_and_dtd_documents_are_rejected(body: bytes) -> None:
    """Broken XML, wrong roots, and entity declarations never yield URLs."""
    with pytest.raises(MalformedSitemapError):
        parse_sitemap(body, 10_000)


def test_deep_nesting_is_rejected() -> None:
    """Each open element costs memory, so nesting is capped."""
    body = b"<urlset>" + b"<a>" * 64 + b"</a>" * 64 + b"</urlset>"
    with pytest.raises(MalformedSitemapError):
        parse_sitemap(body, 10_000)
