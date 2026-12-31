"""Bounded, policy-gated fetcher for robots.txt and sitemap documents."""

from __future__ import annotations

from http.client import HTTPException
from typing import Any, Callable, Optional, Tuple
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin
from urllib.request import Request

from adapters.outbound.network.connection_deadline import ConnectionDeadline
from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.safe_http import SafeHttpOpener
from ports.outbound.document_fetch import (
    FETCH_FAILED,
    REDIRECT_NOT_ALLOWED,
    TARGET_DENIED,
    TOO_MANY_REDIRECTS,
    DocumentFetchPort,
    FetchedDocument,
)
from ports.outbound.errors import OutboundOperationError
from ports.outbound.time_budget import TimeBudget


_TOO_MANY_REQUESTS = 429


class HttpDocumentFetcher(DocumentFetchPort):
    """GET one document through the pinned, policy-checked opener."""

    def __init__(
        self,
        guard: ConnectionGuard,
        user_agent: str,
        timeout_seconds: int,
        max_redirects: int,
    ) -> None:
        """Store the guard and bounds; redirects are followed here, hop by hop."""
        self._guard = guard
        self._user_agent = user_agent
        self._timeout_seconds = timeout_seconds
        self._max_redirects = max_redirects

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
        caller_budget: Optional[TimeBudget] = None,
    ) -> FetchedDocument:
        """Return a 2xx/4xx document; one deadline covers DNS and all hops."""
        current = url
        try:
            with ConnectionDeadline(
                self._guard,
                self._timeout_seconds,
                caller_budget,
            ) as deadline:
                deadline.check_url(current)
                opener = SafeHttpOpener(deadline)
                for _ in range(self._max_redirects + 1):
                    try:
                        document, location = self._request(opener, current, max_bytes)
                    finally:
                        # A cut socket reads like a normal end of headers or body.
                        if deadline.expired:
                            raise TimeoutError("fetch deadline exceeded")
                    if location is None:
                        return document
                    current = self._next_hop(deadline, current, location, may_follow)
        except TargetBlockedError as exc:
            raise OutboundOperationError(TARGET_DENIED, False) from exc
        except (HTTPException, OSError, ValueError) as exc:
            raise OutboundOperationError(
                FETCH_FAILED,
                isinstance(exc, (HTTPException, OSError)),
                cause_type=type(exc).__name__,
            ) from exc
        raise OutboundOperationError(TOO_MANY_REDIRECTS, False)

    def _request(
        self,
        opener: SafeHttpOpener,
        url: str,
        max_bytes: int,
    ) -> Tuple[FetchedDocument, Optional[str]]:
        """Perform one hop, returning either a document or a redirect location."""
        request = Request(url, headers={"User-Agent": self._user_agent})
        try:
            with opener(request, timeout=self._timeout_seconds) as response:
                body = self._read(response, max_bytes + 1)
                return (
                    FetchedDocument(
                        url=url,
                        status_code=response.status,
                        body=body[:max_bytes],
                        truncated=len(body) > max_bytes,
                    ),
                    None,
                )
        except HTTPError as exc:
            location = exc.headers.get("Location") if exc.headers else None
            exc.close()
            if 300 <= exc.code < 400 and location:
                return FetchedDocument(url, exc.code), location
            if 400 <= exc.code < 500 and exc.code != _TOO_MANY_REQUESTS:
                return FetchedDocument(url, exc.code), None
            raise OutboundOperationError(
                FETCH_FAILED,
                True,
                cause_type=f"HTTP_{exc.code}",
            ) from exc

    def _next_hop(
        self,
        deadline: ConnectionDeadline,
        current: str,
        location: str,
        may_follow: Callable[[str], bool],
    ) -> str:
        """Apply Target Policy first, then the caller's narrower crawl scope."""
        target = urldefrag(urljoin(current, location)).url
        deadline.check_url(target)
        if not may_follow(target):
            raise OutboundOperationError(REDIRECT_NOT_ALLOWED, False)
        return target

    def _read(self, response: Any, limit: int) -> bytes:
        """Read up to `limit` bytes and reject a short body."""
        body = response.read(limit)
        if len(body) < limit and getattr(response, "length", None):
            raise OSError("document ended before its declared length")
        return body
