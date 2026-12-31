"""Target Policy enforcement for Chromium navigation and egress."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Tuple

from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.egress_proxy import EgressProxy
from ports.outbound.errors import OutboundOperationError


# WebRTC sends UDP directly to page-chosen addresses, bypassing any HTTP proxy.
_EGRESS_ARGS = ("--force-webrtc-ip-handling-policy=disable_non_proxied_udp",)
# Chromium skips the proxy for loopback and link-local (cloud metadata) by default.
_PROXY_ALL_HOSTS = "<-loopback>"


class NavigationGuard:
    """Check the URL, route Chromium through the egress proxy, bound redirects."""

    def __init__(
        self,
        guard: ConnectionGuard,
        proxy: EgressProxy,
        max_redirects: int,
    ) -> None:
        """Store the policy guard, the proxy, and the redirect limit."""
        self._guard = guard
        self._proxy = proxy
        self._max_redirects = max_redirects

    def launch_args(self) -> Tuple[str, ...]:
        """Chromium flags that close non-proxied network paths."""
        return _EGRESS_ARGS

    def proxy_settings(self) -> Dict[str, str]:
        """Playwright proxy settings, starting the proxy on first use."""
        return {"server": self._proxy.start(), "bypass": _PROXY_ALL_HOSTS}

    async def assert_allowed(self, url: str) -> None:
        """Fail closed before Chromium is asked to load a denied URL or scheme."""
        try:
            await asyncio.to_thread(self._guard.check_url, url)
        except TargetBlockedError as exc:
            raise _denied("policy") from exc
        except OSError as exc:
            raise OutboundOperationError(
                "DNS_RESOLUTION_FAILED",
                True,
                stage="policy",
            ) from exc

    async def navigate(self, page: Any, url: str, timeout_ms: int) -> Any:
        """Run `goto`, classifying policy refusals and long redirect chains."""
        visited: List[str] = [url]

        def _track(request: Any) -> None:
            if request.is_navigation_request() and request.frame == page.main_frame:
                visited.append(request.url)

        page.on("request", _track)
        try:
            response = await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=timeout_ms,
            )
        except Exception as exc:
            if any(self._proxy.denial_for(item) for item in visited):
                raise _denied("goto") from exc
            raise
        self._assert_redirect_limit(response)
        return response

    def _assert_redirect_limit(self, response: Any) -> None:
        hops = 0
        request = getattr(response, "request", None)
        while request is not None and request.redirected_from is not None:
            request = request.redirected_from
            hops += 1
        if hops > self._max_redirects:
            raise OutboundOperationError("TOO_MANY_REDIRECTS", False, stage="goto")


def _denied(stage: str) -> OutboundOperationError:
    """Terminal denial without addresses or policy detail in the message."""
    return OutboundOperationError("TARGET_DENIED", False, stage=stage)
