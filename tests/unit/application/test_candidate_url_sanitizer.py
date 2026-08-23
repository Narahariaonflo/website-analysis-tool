"""Unit tests for crawl candidate sanitization."""

from __future__ import annotations

from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer


def _sanitizer() -> CandidateUrlSanitizer:
    """Build the production-like skip lists for tests."""
    return CandidateUrlSanitizer(
        non_document_extensions=frozenset({"css", "js", "woff2", "png"}),
        non_document_query_parameters=frozenset({"ical"}),
    )


def test_sanitizer_keeps_html_paths() -> None:
    """Document URLs remain eligible."""
    assert _sanitizer().skip_reason("https://example.com/about") is None


def test_sanitizer_skips_malformed_and_non_http() -> None:
    """Empty, scheme-less, and javascript URLs are ignored."""
    sanitizer = _sanitizer()
    assert sanitizer.skip_reason("") == "MALFORMED_URL"
    assert sanitizer.skip_reason("javascript:alert(1)") == "UNSUPPORTED_SCHEME"
    assert sanitizer.skip_reason("mailto:ops@example.com") == "UNSUPPORTED_SCHEME"
    assert sanitizer.skip_reason("https://") == "MALFORMED_URL"


def test_sanitizer_skips_css_woff2_and_ical() -> None:
    """Static assets and calendar feeds are not crawl documents."""
    sanitizer = _sanitizer()
    assert (
        sanitizer.skip_reason("https://example.com/static/app.css")
        == "NON_DOCUMENT_EXTENSION"
    )
    assert (
        sanitizer.skip_reason("https://example.com/font.woff2")
        == "NON_DOCUMENT_EXTENSION"
    )
    assert (
        sanitizer.skip_reason("https://example.com/events/?ical=1")
        == "NON_DOCUMENT_QUERY"
    )


def test_sanitizer_does_not_drop_seed_assets() -> None:
    """Operator-submitted seeds are not filtered by extension rules."""
    assert (
        _sanitizer().skip_reason("https://example.com/theme.css", is_seed=True)
        is None
    )
