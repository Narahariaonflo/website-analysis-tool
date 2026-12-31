"""Outbound contract for bounded crawl-control documents (robots.txt, sitemaps)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Protocol

from ports.outbound.time_budget import TimeBudget


TARGET_DENIED = "TARGET_DENIED"
REDIRECT_NOT_ALLOWED = "REDIRECT_NOT_ALLOWED"
TOO_MANY_REDIRECTS = "TOO_MANY_REDIRECTS"
FETCH_FAILED = "FETCH_FAILED"


@dataclass(frozen=True)
class FetchedDocument:
    """A terminal 2xx or 4xx response with a size-bounded body."""

    url: str
    status_code: int
    body: bytes = b""
    truncated: bool = False

    @property
    def ok(self) -> bool:
        """Return whether the server delivered the document."""
        return 200 <= self.status_code < 300


class DocumentFetchPort(Protocol):
    """Fetch one document under Target Policy, size, time, and redirect limits."""

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
        caller_budget: Optional[TimeBudget] = None,
    ) -> FetchedDocument:
        """Return a 2xx/4xx document.

        ``may_follow`` narrows redirect targets beyond Target Policy. Every
        other outcome raises ``OutboundOperationError`` with one of the codes
        above; only transient failures are retryable. DNS, connects, and reads
        all end by the earlier of the adapter timeout and ``caller_budget``.
        """
