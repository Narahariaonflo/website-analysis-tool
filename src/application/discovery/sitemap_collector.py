"""Collect same-origin page candidates from sitemaps under hard limits."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import time
from typing import Callable, Deque, Dict, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit, urlunsplit

from application.discovery import limitations
from application.discovery.sitemap_parser import (
    MalformedSitemapError,
    SitemapDocument,
    SitemapTooLargeError,
    parse_sitemap,
)
from application.orchestration.url_origin import url_origin
from application.resilience.deadline import Deadline, DeadlineExceededError
from ports.outbound.document_fetch import (
    REDIRECT_NOT_ALLOWED,
    TARGET_DENIED,
    DocumentFetchPort,
    FetchedDocument,
)
from ports.outbound.errors import OutboundOperationError
from ports.outbound.logger import StructuredLoggerPort


_DEFAULT_SITEMAP_PATH = "/sitemap.xml"
_ABSENT_STATUSES = frozenset({404, 410})
_FAILURE_LIMITATIONS = {
    TARGET_DENIED: limitations.SITEMAP_BLOCKED,
    REDIRECT_NOT_ALLOWED: limitations.SITEMAP_REDIRECT_REFUSED,
}


@dataclass(frozen=True)
class SitemapLimits:
    """Bounds on one run's sitemap walk. ``max_documents=0`` disables it."""

    max_documents: int
    max_depth: int
    max_urls: int
    max_bytes: int
    timeout_seconds: int


@dataclass(frozen=True)
class SitemapResult:
    """Deduplicated page URLs plus what was skipped."""

    urls: Tuple[str, ...] = ()
    limitations: Tuple[str, ...] = ()


class SitemapCollector:
    """Walk declared and default sitemaps breadth-first."""

    def __init__(
        self,
        fetcher: DocumentFetchPort,
        limits: SitemapLimits,
        normalize_url: Callable[[str], str],
        logger: StructuredLoggerPort,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Store the fetcher, bounds, and the planner's URL normalizer."""
        self._fetcher = fetcher
        self._limits = limits
        self._normalize_url = normalize_url
        self._logger = logger
        self._clock = clock

    def collect(
        self,
        seed_url: str,
        declared: Sequence[str],
        allows: Callable[[str], bool],
        allows_written: Callable[[str], bool] = lambda _url: True,
        planning_deadline: Optional[Deadline] = None,
    ) -> SitemapResult:
        """Return page URLs from robots-declared sitemaps and ``/sitemap.xml``."""
        if self._limits.max_documents == 0:
            return SitemapResult()
        origin = url_origin(seed_url)
        parts = urlsplit(seed_url)
        default = urlunsplit(
            (parts.scheme, parts.netloc, _DEFAULT_SITEMAP_PATH, "", ""),
        )
        queue: Deque[Tuple[str, int]] = deque()
        queued: Set[str] = set()
        pages: Dict[str, None] = {}
        notes: Set[str] = set()
        deadline = self._clock() + self._limits.timeout_seconds

        def _in_scope(url: str) -> bool:
            try:
                return url_origin(url) == origin and allows(url)
            except ValueError:
                return False

        def _enqueue(raw_urls: Sequence[str], depth: int) -> None:
            # Admission is capped so a hostile index cannot grow the queue.
            for raw_url in raw_urls:
                if self._clock() >= deadline:
                    notes.add(limitations.SITEMAP_LIMIT_REACHED)
                    return
                url = self._same_origin(raw_url, origin, notes)
                if url is None or url in queued:
                    continue
                if not (allows(url) and allows_written(raw_url)):
                    notes.add(limitations.ROBOTS_DISALLOWED_URLS_SKIPPED)
                    continue
                if len(queued) >= self._limits.max_documents:
                    notes.add(limitations.SITEMAP_LIMIT_REACHED)
                    return
                queued.add(url)
                queue.append((url, depth))

        _enqueue((*declared, default), 0)
        while queue:
            url, depth = queue.popleft()
            if self._clock() >= deadline:
                notes.add(limitations.SITEMAP_LIMIT_REACHED)
                break
            try:
                document = self._load(
                    url, url == default, _in_scope, notes, planning_deadline
                )
            except DeadlineExceededError:
                notes.add(limitations.PLANNING_TIMEOUT)
                break
            if document is None:
                continue
            if not document.is_index:
                self._add_pages(document, origin, allows_written, pages, notes)
            elif depth < self._limits.max_depth:
                _enqueue(document.locations, depth + 1)
            else:
                notes.add(limitations.SITEMAP_LIMIT_REACHED)
        return SitemapResult(urls=tuple(pages), limitations=tuple(sorted(notes)))

    def _load(
        self,
        url: str,
        is_default: bool,
        may_follow: Callable[[str], bool],
        notes: Set[str],
        planning_deadline: Optional[Deadline],
    ) -> "SitemapDocument | None":
        """Fetch and parse one sitemap, converting failures into limitations."""

        def _fetch() -> FetchedDocument:
            return self._fetcher.fetch(
                url,
                self._limits.max_bytes,
                may_follow,
                planning_deadline,
            )

        try:
            response = (
                _fetch()
                if planning_deadline is None
                else planning_deadline.call(_fetch)
            )
            if not response.ok:
                # Not publishing the conventional path is normal, not a gap.
                if not (is_default and response.status_code in _ABSENT_STATUSES):
                    self._skip(url, limitations.SITEMAP_UNAVAILABLE, notes)
                return None
            if response.truncated:
                self._skip(url, limitations.SITEMAP_TOO_LARGE, notes)
                return None
            return parse_sitemap(response.body, self._limits.max_bytes)
        except OutboundOperationError as exc:
            if planning_deadline is not None and planning_deadline.expired():
                raise DeadlineExceededError() from exc
            code = _FAILURE_LIMITATIONS.get(exc.code, limitations.SITEMAP_UNAVAILABLE)
        except SitemapTooLargeError:
            code = limitations.SITEMAP_TOO_LARGE
        except MalformedSitemapError:
            code = limitations.SITEMAP_MALFORMED
        self._skip(url, code, notes)
        return None

    def _add_pages(
        self,
        document: SitemapDocument,
        origin: Tuple[str, str, int],
        allows_written: Callable[[str], bool],
        pages: Dict[str, None],
        notes: Set[str],
    ) -> None:
        """Keep unique same-origin pages up to the URL ceiling."""
        for location in document.locations:
            url = self._same_origin(location, origin, notes)
            if url is None or url in pages:
                continue
            # Normalizing re-encodes the query, so match the listed spelling too.
            if url != location and not allows_written(location):
                notes.add(limitations.ROBOTS_DISALLOWED_URLS_SKIPPED)
                continue
            if len(pages) >= self._limits.max_urls:
                notes.add(limitations.SITEMAP_LIMIT_REACHED)
                return
            pages[url] = None

    def _same_origin(
        self,
        raw_url: str,
        origin: Tuple[str, str, int],
        notes: Set[str],
    ) -> "str | None":
        """Normalize a listed URL, dropping malformed and off-origin entries."""
        try:
            url = self._normalize_url(raw_url)
            if url_origin(url) == origin:
                return url
        except ValueError:
            notes.add(limitations.SITEMAP_MALFORMED)
            return None
        notes.add(limitations.SITEMAP_OFF_DOMAIN_SKIPPED)
        return None

    def _skip(self, url: str, code: str, notes: Set[str]) -> None:
        """Record why one sitemap contributed nothing."""
        notes.add(code)
        self._logger.warning("crawl.sitemap_skipped", {"page_url": url, "reason": code})
