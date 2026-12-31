"""Sitemap discovery limits, scope, and redirect safety."""

from __future__ import annotations

import pytest

from application.discovery import limitations
from tests.support.discovery_harness import discover, set_robots, set_sitemap
from tests.support.recording_logger import RecordingLogger
from tests.support.ssrf_sites import METADATA_URL, Site


def test_declared_index_and_default_sitemap_are_deduplicated(bare_sites) -> None:
    """Index children and /sitemap.xml contribute each URL once."""
    public, internal = bare_sites
    origin = public.origin
    set_robots(public, f"Sitemap: {origin}/index.xml\nSitemap: {origin}/sitemap.xml\n")
    set_sitemap(public, "/index.xml", f"{origin}/a.xml", f"{origin}/sitemap.xml", index=True)
    set_sitemap(public, "/a.xml", f"{origin}/one", f"{origin}/two")
    set_sitemap(public, "/sitemap.xml", f"{origin}/two", f"{origin}/three", f"{origin}/two")
    result = discover(public, internal)
    assert sorted(result.sitemap_urls) == [f"{origin}/one", f"{origin}/three", f"{origin}/two"]
    assert result.limitations == ()
    assert public.hits.count("/sitemap.xml") == 1


@pytest.mark.parametrize(
    "body",
    ["<urlset><url><loc>http://broken", "<html>spa catch-all</html>"],
)
def test_malformed_sitemap_is_a_limitation_and_siblings_survive(bare_sites, body: str) -> None:
    """One broken sitemap does not discard another."""
    public, internal = bare_sites
    origin = public.origin
    set_robots(public, f"Sitemap: {origin}/broken.xml\n")
    public.pages["/broken.xml"] = body
    set_sitemap(public, "/sitemap.xml", f"{origin}/ok")
    result = discover(public, internal)
    assert result.sitemap_urls == (f"{origin}/ok",)
    assert result.limitations == (limitations.SITEMAP_MALFORMED,)


def test_off_domain_sitemaps_and_urls_are_never_followed(bare_sites) -> None:
    """Neither an off-origin sitemap nor an off-origin page is used."""
    public, internal = bare_sites
    origin = public.origin
    other = Site("127.0.0.1")
    try:
        set_robots(public, f"Sitemap: {other.origin}/s.xml\nSitemap: {internal.origin}/s.xml\n")
        set_sitemap(
            public,
            "/sitemap.xml",
            "https://other.example/x",
            f"{other.origin}/y",
            METADATA_URL,
            "http://[",
            f"{origin}/ok",
        )
        result = discover(public, internal)
    finally:
        other.close()
    assert result.sitemap_urls == (f"{origin}/ok",)
    assert limitations.SITEMAP_OFF_DOMAIN_SKIPPED in result.limitations
    assert other.hits == []
    assert internal.hits == []


@pytest.mark.parametrize("sitemap_path", ["/sitemap.xml", "/declared.xml"])
def test_sitemap_redirect_to_private_address_is_blocked(bare_sites, sitemap_path: str) -> None:
    """The private destination receives no connection."""
    public, internal = bare_sites
    set_robots(public, f"Sitemap: {public.origin}/declared.xml\n")
    public.statuses["/declared.xml"] = 404
    public.redirects[sitemap_path] = f"{internal.origin}/secret"
    logger = RecordingLogger()
    result = discover(public, internal, logger)
    assert limitations.SITEMAP_BLOCKED in result.limitations
    assert result.sitemap_urls == ()
    assert internal.hits == []


@pytest.mark.parametrize(
    "location_kind",
    ["other_origin", "disallowed"],
)
def test_sitemap_redirect_outside_crawl_scope_is_refused(bare_sites, location_kind: str) -> None:
    """Public but out-of-scope redirect targets are not requested either."""
    public, internal = bare_sites
    other = Site("127.0.0.1")
    set_robots(public, "User-agent: *\nDisallow: /hidden\n")
    public.redirects["/sitemap.xml"] = (
        f"{other.origin}/s.xml" if location_kind == "other_origin" else "/hidden/s.xml"
    )
    try:
        result = discover(public, internal)
    finally:
        other.close()
    assert result.limitations == (limitations.SITEMAP_REDIRECT_REFUSED,)
    assert other.hits == []
    assert "/hidden/s.xml" not in public.hits


def test_same_origin_sitemap_redirect_is_followed(bare_sites) -> None:
    """Ordinary sitemap redirects keep working."""
    public, internal = bare_sites
    public.redirects["/sitemap.xml"] = "/moved.xml"
    set_sitemap(public, "/moved.xml", f"{public.origin}/ok")
    assert discover(public, internal).sitemap_urls == (f"{public.origin}/ok",)


def test_index_depth_document_and_url_limits(bare_sites) -> None:
    """Every sitemap ceiling stops the walk and says so."""
    public, internal = bare_sites
    origin = public.origin
    set_sitemap(public, "/sitemap.xml", f"{origin}/l1.xml", index=True)
    set_sitemap(public, "/l1.xml", f"{origin}/l2.xml", index=True)
    set_sitemap(public, "/l2.xml", f"{origin}/a", f"{origin}/b", f"{origin}/c")

    deep = discover(public, internal, sitemap_max_depth=1)
    few_documents = discover(public, internal, sitemap_max_documents=2)
    few_urls = discover(public, internal, sitemap_max_urls=2)

    for result in (deep, few_documents):
        assert result.sitemap_urls == ()
        assert result.limitations == (limitations.SITEMAP_LIMIT_REACHED,)
    assert few_urls.sitemap_urls == (f"{origin}/a", f"{origin}/b")
    assert few_urls.limitations == (limitations.SITEMAP_LIMIT_REACHED,)


def test_self_referencing_index_terminates(bare_sites) -> None:
    """A cycle is fetched once."""
    public, internal = bare_sites
    set_sitemap(public, "/sitemap.xml", f"{public.origin}/sitemap.xml", index=True)
    assert discover(public, internal).limitations == ()
    assert public.hits.count("/sitemap.xml") == 1


def test_oversized_and_unavailable_sitemaps(bare_sites) -> None:
    """Size and status failures are limitations."""
    public, internal = bare_sites
    origin = public.origin
    set_robots(public, f"Sitemap: {origin}/gone.xml\n")
    public.statuses["/gone.xml"] = 404
    set_sitemap(public, "/sitemap.xml", *[f"{origin}/{n}" for n in range(50)])
    result = discover(public, internal, sitemap_max_bytes=200)
    assert result.limitations == (
        limitations.SITEMAP_TOO_LARGE,
        limitations.SITEMAP_UNAVAILABLE,
    )


@pytest.mark.parametrize("overrides", [{"sitemap_max_documents": 0}, {}])
def test_sitemaps_are_skipped_when_disabled_or_not_needed(bare_sites, overrides) -> None:
    """Depth zero or a zero document budget fetches robots.txt only."""
    public, internal = bare_sites
    discover(public, internal, include_sitemaps=bool(overrides), **overrides)
    assert public.hits == ["/robots.txt"]
