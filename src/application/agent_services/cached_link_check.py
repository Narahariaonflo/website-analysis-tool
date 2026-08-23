"""Thread-safe memoization of link-check results by normalized target URL."""

from __future__ import annotations

from threading import Lock
from urllib.parse import urlsplit, urlunsplit

from ports.outbound.link_check import LinkCheckPort
from ports.outbound.results import LinkCheckResult


class CachedLinkCheck:
    """Reuse probe outcomes for the same target across pages in one process."""

    def __init__(self, inner: LinkCheckPort) -> None:
        """Wrap an inner checker with a lock-guarded result map."""
        self._inner = inner
        self._lock = Lock()
        self._results: dict[str, LinkCheckResult] = {}
        self._hits = 0
        self._misses = 0

    def snapshot(self) -> tuple[int, int]:
        """Return cumulative cache hits and inner-check misses."""
        with self._lock:
            return self._hits, self._misses

    def check(self, source_url: str, target_url: str) -> LinkCheckResult:
        """Return a cached probe, or record the first completed inner check."""
        key = normalize_link_target(target_url)
        with self._lock:
            cached = self._results.get(key)
            if cached is not None:
                self._hits += 1
        if cached is not None:
            return _with_source(cached, source_url, target_url)
        result = self._inner.check(source_url, target_url)
        with self._lock:
            self._misses += 1
            stored = self._results.setdefault(key, result)
        return _with_source(stored, source_url, target_url)


def normalize_link_target(url: str) -> str:
    """Lowercase host/scheme and drop default ports for cache keys."""
    text = url.strip()
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not scheme or not host:
        return text
    port = parts.port
    if port is None or (scheme == "http" and port == 80) or (
        scheme == "https" and port == 443
    ):
        netloc = host
    else:
        netloc = f"{host}:{port}"
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def _with_source(
    stored: LinkCheckResult,
    source_url: str,
    target_url: str,
) -> LinkCheckResult:
    """Attach the current page as source without changing probe evidence."""
    return LinkCheckResult(
        source_url=source_url,
        target_url=target_url,
        status_code=stored.status_code,
        redirect_chain=stored.redirect_chain,
    )
