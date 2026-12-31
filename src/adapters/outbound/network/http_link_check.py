"""HTTP link status and redirect-chain adapter."""

from __future__ import annotations

from typing import Callable, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urljoin
from urllib.request import Request

from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.safe_http import SafeHttpOpener
from ports.outbound.link_check import LinkCheckPort
from ports.outbound.policy import TargetPolicyPort
from ports.outbound.results import LinkCheckResult


class HttpLinkCheckAdapter(LinkCheckPort):
    """Probe approved links with bounded redirects and GET confirmation."""

    def __init__(
        self,
        target_policy: TargetPolicyPort,
        timeout_seconds: int,
        max_redirects: int,
        opener: Optional[Callable[..., object]] = None,
    ) -> None:
        """Store policy, bounds, and a single-hop opener (redirects are followed here)."""
        self._target_policy = target_policy
        self._timeout_seconds = timeout_seconds
        self._max_redirects = max_redirects
        self._opener = opener or SafeHttpOpener(ConnectionGuard(target_policy))

    def check(self, source_url: str, target_url: str) -> LinkCheckResult:
        """Return the final status after redirects; GET overrides a misleading HEAD."""
        decision = self._target_policy.evaluate(target_url)
        if not decision.allowed:
            return _policy_denied(source_url, target_url, (), "NONE")
        head = self._probe(source_url, target_url, "HEAD")
        if not _needs_get_confirmation(head):
            return head
        get = self._probe(source_url, target_url, "GET")
        if _is_success(get.status_code):
            return get
        if head.status_code in {404, 410} and get.status_code == 0:
            return get
        if get.status_code != 0:
            return get
        return head

    def _probe(
        self,
        source_url: str,
        target_url: str,
        method: str,
    ) -> LinkCheckResult:
        """Follow redirects for one HTTP method, re-applying policy to each hop."""
        chain: List[str] = [target_url]
        current = target_url
        for _ in range(self._max_redirects + 1):
            try:
                status, location = self._request(current, method)
                if not (location and 300 <= status < 400):
                    return LinkCheckResult(
                        source_url=source_url,
                        target_url=target_url,
                        status_code=status,
                        redirect_chain=tuple(chain),
                        probe_method=method,
                    )
                current = urljoin(current, location)
                chain.append(current)
                if not self._target_policy.evaluate(urldefrag(current).url).allowed:
                    return _policy_denied(source_url, target_url, tuple(chain), method)
            except TargetBlockedError:
                return _policy_denied(source_url, target_url, tuple(chain), method)
            except (URLError, TimeoutError, OSError, ValueError):
                break
        return LinkCheckResult(
            source_url=source_url,
            target_url=target_url,
            status_code=0,
            redirect_chain=tuple(chain),
            error_kind="network_failure",
            probe_method=method,
        )

    def _request(self, url: str, method: str) -> Tuple[int, Optional[str]]:
        """Send one request and return its status and Location header."""
        request = Request(
            url,
            method=method,
            headers={"User-Agent": "orca-link-check/1.0"},
        )
        try:
            with self._opener(request, timeout=self._timeout_seconds) as response:
                headers = getattr(response, "headers", {}) or {}
                return int(getattr(response, "status", 200)), headers.get("Location")
        except HTTPError as exc:
            headers = getattr(exc, "headers", None) or {}
            location = headers.get("Location") if hasattr(headers, "get") else None
            if getattr(exc, "fp", None) is not None:
                exc.close()
            return int(exc.code), location


def _policy_denied(
    source_url: str,
    target_url: str,
    chain: Tuple[str, ...],
    method: str,
) -> LinkCheckResult:
    """A refused destination is never reported as broken or healthy."""
    return LinkCheckResult(
        source_url=source_url,
        target_url=target_url,
        status_code=0,
        redirect_chain=chain,
        error_kind="policy_denied",
        probe_method=method,
    )


def _is_success(status_code: int) -> bool:
    """Return whether the final HTTP status is a successful document response."""
    return 200 <= status_code < 400


def _needs_get_confirmation(result: LinkCheckResult) -> bool:
    """GET when HEAD is not a successful final response (including 404/405)."""
    if result.error_kind == "policy_denied":
        return False
    return not _is_success(result.status_code)
