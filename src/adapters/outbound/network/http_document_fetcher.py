"""Bounded, policy-gated fetcher for robots.txt and sitemap documents."""

from __future__ import annotations

from http.client import HTTPException
import time
from typing import Any, Callable, Optional, Tuple
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin
from urllib.request import Request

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


_READ_CHUNK_BYTES = 65_536
_TOO_MANY_REQUESTS = 429


class HttpDocumentFetcher(DocumentFetchPort):
    """GET one document through the pinned, policy-checked opener."""

    def __init__(
        self,
        guard: ConnectionGuard,
        user_agent: str,
        timeout_seconds: int,
        max_redirects: int,
        opener: Optional[Callable[..., Any]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Store the guard and bounds; redirects are followed here, hop by hop."""
        self._guard = guard
        self._user_agent = user_agent
        self._timeout_seconds = timeout_seconds
        self._max_redirects = max_redirects
        self._opener = opener or SafeHttpOpener(guard)
        self._clock = clock

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
    ) -> FetchedDocument:
        """Return a 2xx/4xx document; one deadline covers all redirect hops."""
        deadline = self._clock() + self._timeout_seconds
        current = url
        try:
            self._guard.check_url(current)
            for _ in range(self._max_redirects + 1):
                document, location = self._request(current, max_bytes, deadline)
                if location is None:
                    return document
                current = self._next_hop(current, location, may_follow)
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
        url: str,
        max_bytes: int,
        deadline: float,
    ) -> Tuple[FetchedDocument, Optional[str]]:
        """Perform one hop, returning either a document or a redirect location."""
        request = Request(url, headers={"User-Agent": self._user_agent})
        try:
            with self._opener(request, timeout=self._timeout_seconds) as response:
                body = self._read(response, max_bytes + 1, deadline)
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
        current: str,
        location: str,
        may_follow: Callable[[str], bool],
    ) -> str:
        """Apply Target Policy first, then the caller's narrower crawl scope."""
        target = urldefrag(urljoin(current, location)).url
        self._guard.check_url(target)
        if not may_follow(target):
            raise OutboundOperationError(REDIRECT_NOT_ALLOWED, False)
        return target

    def _read(self, response: Any, limit: int, deadline: float) -> bytes:
        """Read up to `limit` bytes; a slow drip cannot outlast the deadline."""
        chunks = []
        size = 0
        while size < limit:
            if self._clock() > deadline:
                raise TimeoutError("document read deadline exceeded")
            chunk = response.read1(min(_READ_CHUNK_BYTES, limit - size))
            if not chunk:
                if getattr(response, "length", None):
                    raise OSError("document ended before its declared length")
                break
            chunks.append(chunk)
            size += len(chunk)
        return b"".join(chunks)
