"""Simple header and timing probe adapter."""

from __future__ import annotations

from http.client import HTTPException
from time import perf_counter
from typing import Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request

from adapters.outbound.network.connection_deadline import ConnectionDeadline
from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.safe_http import (
    DEFAULT_MAX_REDIRECTS,
    SafeHttpOpener,
    TooManyRedirectsError,
)
from ports.outbound.errors import OutboundOperationError
from ports.outbound.header_probe import HeaderProbePort
from ports.outbound.policy import TargetPolicyPort
from ports.outbound.results import HeaderProbeResult


class SimpleHeaderProbeAdapter(HeaderProbePort):
    """Probe approved URLs for headers and coarse timings."""

    def __init__(
        self,
        target_policy: TargetPolicyPort,
        timeout_seconds: int,
        guard: Optional[ConnectionGuard] = None,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
    ) -> None:
        """Store the bounds and the connect-time guard."""
        self._timeout_seconds = timeout_seconds
        self._guard = guard or ConnectionGuard(target_policy)
        self._max_redirects = max_redirects

    def probe(self, url: str) -> HeaderProbeResult:
        """Return bounded header/timing evidence for one URL.

        One deadline covers DNS, connects, every redirect hop, and headers.
        """
        try:
            with ConnectionDeadline(self._guard, self._timeout_seconds) as deadline:
                if not deadline.evaluate(url).allowed:
                    raise OutboundOperationError("TARGET_DENIED", False)
                request = Request(url, headers={"User-Agent": "orca-header-probe/1.0"})
                opener = SafeHttpOpener(deadline, self._max_redirects)
                started = perf_counter()
                try:
                    with opener(request, timeout=self._timeout_seconds) as response:
                        status = int(getattr(response, "status", 200))
                        raw_headers = getattr(response, "headers", {}) or {}
                except HTTPError as exc:
                    status = int(exc.code)
                    raw_headers = getattr(exc, "headers", {}) or {}
                # A cut socket reads like a normal end of the headers.
                if deadline.expired:
                    raise OutboundOperationError("HEADER_PROBE_FAILED", True)
        except TargetBlockedError as exc:
            raise OutboundOperationError("TARGET_DENIED", False) from exc
        except TooManyRedirectsError as exc:
            raise OutboundOperationError("TOO_MANY_REDIRECTS", False) from exc
        except (HTTPException, URLError, TimeoutError, OSError, ValueError) as exc:
            raise OutboundOperationError("HEADER_PROBE_FAILED", True) from exc
        elapsed_ms = (perf_counter() - started) * 1000.0
        headers: Dict[str, str] = {
            str(name): str(value)
            for name, value in dict(raw_headers).items()
            if str(name).lower()
            not in {"authorization", "cookie", "set-cookie", "proxy-authorization"}
        }
        return HeaderProbeResult(
            page_url=url,
            status_code=status,
            headers=headers,
            timings_ms={"ttfb": elapsed_ms, "document": elapsed_ms},
        )
