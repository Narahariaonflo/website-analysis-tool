"""Apply the shared RetryPolicy to document fetches."""

from __future__ import annotations

import time
from typing import Callable

from application.resilience.retry import retry_operation
from domain.value_objects.operational import RetryPolicy
from ports.outbound.document_fetch import DocumentFetchPort, FetchedDocument


class RetryingDocumentFetcher(DocumentFetchPort):
    """Retry transient failures; the wrapped adapter must not retry itself."""

    def __init__(
        self,
        inner: DocumentFetchPort,
        retry_policy: RetryPolicy,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        """Store the adapter and policy."""
        self._inner = inner
        self._retry_policy = retry_policy
        self._sleeper = sleeper

    def fetch(
        self,
        url: str,
        max_bytes: int,
        may_follow: Callable[[str], bool],
    ) -> FetchedDocument:
        """Fetch with exponential backoff and jitter."""
        return retry_operation(
            lambda: self._inner.fetch(url, max_bytes, may_follow),
            self._retry_policy,
            sleeper=self._sleeper,
        )
