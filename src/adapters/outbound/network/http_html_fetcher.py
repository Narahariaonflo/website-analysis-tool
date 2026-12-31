"""Policy-gated HTML fetcher for crawl link discovery."""

from __future__ import annotations

from http.client import HTTPException
from typing import Optional
from urllib.error import URLError
from urllib.request import Request

from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.connection_deadline import ConnectionDeadline
from adapters.outbound.network.safe_http import (
    DEFAULT_MAX_REDIRECTS,
    SafeHttpOpener,
)
from ports.outbound.policy import TargetPolicyPort


class HttpHtmlFetcher:
    """Fetch bounded HTML only after Target Policy approval."""

    def __init__(
        self,
        target_policy: TargetPolicyPort,
        timeout_seconds: int,
        max_bytes: int,
        guard: Optional[ConnectionGuard] = None,
        user_agent: str = "orca-link-discovery/1.0",
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
    ) -> None:
        """Store policy, bounds, and the connect-time guard."""
        self._target_policy = target_policy
        self._timeout_seconds = timeout_seconds
        self._max_bytes = max_bytes
        self._user_agent = user_agent
        self._guard = guard or ConnectionGuard(target_policy)
        self._max_redirects = max_redirects

    def fetch(self, url: str) -> str:
        """Return HTML text or an empty document when denied/unavailable.

        One deadline covers every hop, its headers, and the body.
        """
        decision = self._target_policy.evaluate(url)
        if not decision.allowed:
            return ""
        request = Request(url, headers={"User-Agent": self._user_agent})
        try:
            with ConnectionDeadline(self._guard, self._timeout_seconds) as deadline:
                opener = SafeHttpOpener(deadline, self._max_redirects)
                with opener(request, timeout=self._timeout_seconds) as response:
                    payload = response.read(self._max_bytes + 1)
                # A cut socket reads like a normal end of the body.
                if deadline.expired:
                    return ""
        except (
            TargetBlockedError,
            HTTPException,
            URLError,
            TimeoutError,
            OSError,
            ValueError,
        ):
            return ""
        if len(payload) > self._max_bytes:
            payload = payload[: self._max_bytes]
        return payload.decode("utf-8", errors="replace")
