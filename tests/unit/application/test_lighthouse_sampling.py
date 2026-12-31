"""Unit tests for deterministic Lighthouse page sampling."""

from application.performance.lighthouse_sampling import select_lighthouse_pages


def test_seed_is_always_measured_when_present() -> None:
    """The submitted URL stays first even when it appears later in the plan."""
    planned = (
        "https://example.com/a",
        "https://example.com/",
        "https://example.com/b",
    )
    measured, omitted = select_lighthouse_pages("https://example.com/", planned, 2)
    assert measured == ("https://example.com/", "https://example.com/a")
    assert omitted == 1


def test_respects_configured_cap() -> None:
    """Only the first N stable planned URLs are measured."""
    planned = tuple(f"https://example.com/p{i}" for i in range(5))
    measured, omitted = select_lighthouse_pages("https://example.com/p0", planned, 2)
    assert measured == ("https://example.com/p0", "https://example.com/p1")
    assert omitted == 3