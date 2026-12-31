"""Thread-safe memoization of link-check results by normalized target URL."""

from __future__ import annotations

from threading import Event, Lock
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
        self._inflight: dict[str, Event] = {}
        self._hits = 0
        self._misses = 0

    def snapshot(self) -> tuple[int, int]:
        """Return cumulative cache hits and inner-check misses."""
        with self._lock:
            return self._hits, self._misses

    def check(self, source_url: str, target_url: str) -> LinkCheckResult:
        """Return a cached probe, coalescing in-flight checks for the same URL."""
        key = normalize_link_target(target_url)
        owner = False
        event: Event | None = None
        with self._lock:
            cached = self._results.get(key)
            if cached is not None:
                self._hits += 1
            else:
                existing = self._inflight.get(key)
                if existing is not None:
                    event = existing
                else:
                    event = Event()
                    self._inflight[key] = event
                    owner = True
        if cached is not None:
            return _with_source(cached, source_url, target_url)
        if not owner and event is not None:
            event.wait()
            with self._lock:
                stored = self._results.get(key)
                if stored is not None:
                    self._hits += 1
                    return _with_source(stored, source_url, target_url)
            return self.check(source_url, target_url)
        try:
            result = self._inner.check(source_url, target_url)
        except Exception:
            with self._lock:
                self._inflight.pop(key, None)
            if event is not None:
                event.set()
            raise
        with self._lock:
            self._misses += 1
            stored = self._results.setdefault(key, result)
            self._inflight.pop(key, None)
        if event is not None:
            event.set()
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
        error_kind=stored.error_kind,
        probe_method=stored.probe_method,
    )
