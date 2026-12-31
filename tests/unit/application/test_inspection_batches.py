"""Inspection batch slicing, scopes, and resume helpers."""

from __future__ import annotations

from application.orchestration.finding_aggregation import classify_finding_scopes
from domain.entities.inspection_batch import (
    COMPLETED,
    PENDING,
    next_incomplete,
    slice_page_urls,
)


def test_slice_page_urls_uses_batch_size_not_site_ceiling() -> None:
    """45 planned pages become three batches of 20, 20, and 5."""
    urls = tuple(f"https://example.com/{index}" for index in range(45))
    batches = slice_page_urls(urls, 20)
    assert len(batches) == 3
    assert [len(item.page_urls) for item in batches] == [20, 20, 5]
    assert batches[0].batch_index == 1
    assert batches[2].page_urls[-1] == "https://example.com/44"


def test_next_incomplete_skips_completed_batches() -> None:
    """Resume starts at the first non-COMPLETED batch."""
    batches = list(slice_page_urls(("https://a/", "https://b/", "https://c/"), 1))
    batches[0].state = COMPLETED
    nxt = next_incomplete(tuple(batches))
    assert nxt is not None
    assert nxt.batch_index == 2
    assert nxt.state == PENDING


def test_finding_scopes_page_recurring_and_site_wide() -> None:
    """Scope uses occurrence count and fraction of scanned pages."""
    scopes = classify_finding_scopes(
        {
            "one": ("https://example.com/a",),
            "two": ("https://example.com/a", "https://example.com/b"),
            "all": (
                "https://example.com/a",
                "https://example.com/b",
                "https://example.com/c",
            ),
        },
        pages_scanned=5,
    )
    assert scopes["one"]["scope"] == "page"
    assert scopes["two"]["scope"] == "recurring"
    assert scopes["all"]["scope"] == "site_wide"
    assert scopes["all"]["occurrence_count"] == 3
