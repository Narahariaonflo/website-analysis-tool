"""End-to-end planning, status, and report with robots.txt and sitemaps."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, List, Tuple

import pytest
from pytest import MonkeyPatch

from application.discovery import limitations
from tests.acceptance.conftest import build_test_client
from tests.support.discovery_harness import set_sitemap
from tests.support.snapshot_browser import SnapshotBrowserAdapter
from tests.support.ssrf_sites import Site


class RecordingBrowser(SnapshotBrowserAdapter):
    """Remember which pages were captured."""

    def __init__(self) -> None:
        """Start with no captures."""
        super().__init__()
        self.urls: List[str] = []

    async def capture_page(self, request):
        """Record then delegate."""
        self.urls.append(request.page_url)
        return await super().capture_page(request)


@pytest.fixture()
def site() -> Iterator[Site]:
    """One public-equivalent loopback site."""
    server = Site("127.0.0.1")
    try:
        yield server
    finally:
        server.close()


def _run(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
    max_depth: int = 1,
    path: str = "/",
) -> Tuple[dict, RecordingBrowser]:
    monkeypatch.setenv("RETRY_BASE_DELAY_MS", "1")
    monkeypatch.setenv("RETRY_MAX_DELAY_MS", "1")
    browser = RecordingBrowser()
    client, _container = build_test_client(tmp_path, monkeypatch, browser=browser)
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": f"{site.origin}{path}",
            "scan_preferences": {"max_pages": 5, "max_depth": max_depth},
        },
    )
    status = client.get(f"/api/v1/analysis-runs/{created.json()['run_id']}")
    return status.json(), browser


def _paths(site: Site, browser: RecordingBrowser) -> List[str]:
    return sorted(url[len(site.origin) :] for url in browser.urls)


def test_sitemap_pages_are_planned_and_disallowed_pages_are_never_crawled(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
) -> None:
    """Disallow covers both HTML links and sitemap entries."""
    origin = site.origin
    site.pages["/robots.txt"] = "User-agent: *\nDisallow: /private\n"
    site.pages["/"] = '<a href="/linked">a</a><a href="/private/linked">b</a>'
    site.pages["/sitemap.xml"] = (
        f"<urlset><url><loc>{origin}/orphan</loc></url>"
        f"<url><loc>{origin}/linked</loc></url>"
        f"<url><loc>{origin}/private/listed</loc></url>"
        f"<url><loc>{origin}/admin/listed</loc></url></urlset>"
    )

    status, browser = _run(tmp_path, monkeypatch, site, max_depth=2)

    assert _paths(site, browser) == ["/", "/linked", "/orphan"]
    assert not any(path.startswith("/private") for path in site.gets)
    assert "/private/listed" not in site.hits
    # Link validation on a scanned page is not crawling: it still sends HEAD.
    assert "/private/linked" in site.hits
    assert limitations.ROBOTS_DISALLOWED_URLS_SKIPPED in status["limitations"]
    assert status["state"] == "COMPLETED"


def test_sitemap_problems_do_not_make_the_run_partial_or_add_findings(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
) -> None:
    """Crawl-input failures are coverage notes, not site defects."""
    site.statuses["/robots.txt"] = 404
    site.pages["/sitemap.xml"] = "<urlset><url>"

    status, browser = _run(tmp_path, monkeypatch, site)

    assert _paths(site, browser) == ["/"]
    assert limitations.SITEMAP_MALFORMED in status["limitations"]
    assert status["state"] == "COMPLETED"


def test_large_sitemap_adds_no_planning_requests_and_stays_completed(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
) -> None:
    """Sitemap entries are candidates, not extra fetches or execution gaps."""
    site.statuses["/robots.txt"] = 404
    listed = "".join(
        f"<url><loc>{site.origin}/s{index}</loc></url>" for index in range(300)
    )
    site.pages["/sitemap.xml"] = f"<urlset>{listed}</urlset>"

    status, browser = _run(tmp_path, monkeypatch, site)

    assert _paths(site, browser) == ["/", "/s0", "/s1", "/s2", "/s3"]
    assert set(site.hits) == {"/robots.txt", "/sitemap.xml", "/", "/s0", "/s1", "/s2", "/s3"}
    assert limitations.SITEMAP_LIMIT_REACHED in status["limitations"]
    assert status["state"] == "COMPLETED"


def test_unreachable_robots_audits_only_the_seed_as_partial(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
) -> None:
    """The submitted page is audited; nothing is expanded."""
    site.statuses["/robots.txt"] = 503
    site.pages["/"] = '<a href="/linked">a</a>'

    status, browser = _run(tmp_path, monkeypatch, site)

    assert _paths(site, browser) == ["/"]
    assert "/linked" not in site.hits[: site.hits.index("/") + 1]
    assert "/sitemap.xml" not in site.hits
    assert limitations.ROBOTS_TXT_UNREACHABLE in status["limitations"]
    assert status["state"] == "PARTIAL"


def test_disallowed_seed_fails_with_a_clear_reason_and_no_capture(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
) -> None:
    """robots.txt can refuse the whole audit."""
    site.pages["/robots.txt"] = "User-agent: *\nDisallow: /\n"

    status, browser = _run(tmp_path, monkeypatch, site)

    assert status["state"] == "FAILED"
    assert "robots.txt disallows the submitted URL" in str(status)
    assert limitations.ROBOTS_TXT_DISALLOWS_SEED in status["limitations"]
    assert browser.urls == []
    assert site.hits == ["/robots.txt"]


@pytest.mark.parametrize(
    ("rule", "written"),
    [
        ("/search?q=a/b", "/search?q=a/b"),
        ("/*?sort=price&page=", "/list?sort=price&page=2"),
        ("/print?full$", "/print?full"),
    ],
)
@pytest.mark.parametrize("source", ["link", "sitemap", "seed"])
def test_rules_apply_to_the_url_as_written(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
    source: str,
    rule: str,
    written: str,
) -> None:
    """Query re-encoding and re-ordering must not slip past a Disallow."""
    site.pages["/robots.txt"] = f"User-agent: *\nDisallow: {rule}\n"
    seed = written if source == "seed" else "/"
    if source == "link":
        site.pages["/"] = f'<a href="{written}">a</a>'
    if source == "sitemap":
        location = f"{site.origin}{written}".replace("&", "&amp;")
        set_sitemap(site, "/sitemap.xml", location)

    status, browser = _run(tmp_path, monkeypatch, site, path=seed)

    assert _paths(site, browser) == ([] if source == "seed" else ["/"])
    expected = (
        limitations.ROBOTS_TXT_DISALLOWS_SEED
        if source == "seed"
        else limitations.ROBOTS_DISALLOWED_URLS_SKIPPED
    )
    assert expected in status["limitations"]


@pytest.mark.parametrize(
    "href",
    ["http://example.com:99999/", "http://example.com:port/", "http://[broken/"],
)
def test_malformed_link_does_not_stop_planning(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
    href: str,
) -> None:
    """An unparseable href is dropped and the page's other links survive."""
    site.statuses["/robots.txt"] = 404
    site.pages["/"] = f'<a href="{href}">bad</a><a href="/linked">good</a>'
    monkeypatch.setattr(SnapshotBrowserAdapter, "_links", lambda *_args: ())

    status, browser = _run(tmp_path, monkeypatch, site)

    assert _paths(site, browser) == ["/", "/linked"]


@pytest.mark.parametrize("link", ["/list?utm_source=nav", "/list?", "/list#top"])
def test_rewritten_link_to_an_allowed_url_is_still_crawled(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    site: Site,
    link: str,
) -> None:
    """Stripped tracking parameters and fragments do not count as a query."""
    site.pages["/robots.txt"] = "User-agent: *\nDisallow: /*?\n"
    site.pages["/"] = f'<a href="{link}">a</a>'

    status, browser = _run(tmp_path, monkeypatch, site)

    assert _paths(site, browser) == ["/", "/list"]
