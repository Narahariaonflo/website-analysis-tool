"""The sitemap queue stays within the document budget."""

from __future__ import annotations

import tracemalloc
from typing import Callable, List

from application.discovery import limitations
from application.discovery.sitemap_collector import SitemapCollector, SitemapLimits
from ports.outbound.document_fetch import FetchedDocument
from tests.support.recording_logger import RecordingLogger


class _IndexFetcher:
    """Answer every request with an index of 10,000 new children."""

    def __init__(self) -> None:
        self.urls: List[str] = []
        self.retained_bytes: List[int] = []

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
        caller_budget: object = None,
    ) -> FetchedDocument:
        self.retained_bytes.append(tracemalloc.get_traced_memory()[0])
        self.urls.append(url)
        children = "".join(
            f"<sitemap><loc>https://example.com/{len(self.urls)}-{index}</loc></sitemap>"
            for index in range(10_000)
        )
        body = f"<sitemapindex>{children}</sitemapindex>".encode()
        return FetchedDocument(url, 200, body)


def test_children_beyond_the_document_budget_are_not_retained() -> None:
    """A hostile index tree must not grow a queue it can never drain."""
    fetcher = _IndexFetcher()
    collector = SitemapCollector(
        fetcher,
        SitemapLimits(5, 2, 200, 1_000_000, 60),
        lambda url: url,
        RecordingLogger(),
    )

    tracemalloc.start()
    try:
        result = collector.collect("https://example.com/", (), lambda _url: True)
    finally:
        tracemalloc.stop()

    assert len(fetcher.urls) == 5
    # Keeping each index's children would add over 1 MB per fetched document.
    assert fetcher.retained_bytes[-1] - fetcher.retained_bytes[1] < 500_000
    assert result.limitations == (limitations.SITEMAP_LIMIT_REACHED,)
