"""NavigationGuard builders for browser-adapter tests."""

from __future__ import annotations

from typing import Optional

from adapters.outbound.browser.navigation_guard import NavigationGuard
from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.egress_proxy import EgressProxy
from adapters.outbound.network.socket_dns_resolver import SocketDnsResolver
from application.policy_services.target_policy import TargetPolicyService


class _AllowAllGuard:
    def check_url(self, url: str) -> None:
        return None


class _NoProxy:
    def start(self) -> str:
        return "http://127.0.0.1:1"

    def denial_for(self, url: str) -> Optional[str]:
        return None


def open_navigation_guard(max_redirects: int = 5) -> NavigationGuard:
    """Permit every URL without DNS or a listening proxy."""
    return NavigationGuard(_AllowAllGuard(), _NoProxy(), max_redirects)


def loopback_navigation_guard(max_redirects: int = 5) -> NavigationGuard:
    """Real policy and proxy for real-Chromium tests against loopback fixtures."""
    policy = TargetPolicyService(
        resolver=SocketDnsResolver(),
        allowed_ports=(80, 443),
        denied_domains=(),
        max_url_length_bytes=2048,
        allow_loopback_targets=True,
    )
    guard = ConnectionGuard(policy)
    return NavigationGuard(guard, EgressProxy(guard, 10), max_redirects)
