"""SSRF regressions for the urllib-based adapters using their real openers."""

from __future__ import annotations

import socket
import ssl
from typing import Any, Iterator, List, Tuple

import pytest

from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.http_html_fetcher import HttpHtmlFetcher
from adapters.outbound.network.http_link_check import HttpLinkCheckAdapter
from adapters.outbound.network.safe_http import SafeHttpOpener
from adapters.outbound.network.simple_header_probe import SimpleHeaderProbeAdapter
from ports.outbound.errors import OutboundOperationError
from tests.support.ssrf_sites import (
    INTERNAL_MARKER,
    METADATA_URL,
    Site,
    TableResolver,
    loopback_policy,
    public_and_internal,
)


PUBLIC_ADDRESS = "93.184.216.34"


@pytest.fixture()
def sites() -> Iterator[Tuple[Site, Site]]:
    """Serve one allowed and one forbidden loopback site."""
    with public_and_internal() as pair:
        yield pair


def _fetcher(policy: Any) -> HttpHtmlFetcher:
    return HttpHtmlFetcher(policy, timeout_seconds=2, max_bytes=10_000)


def _checker(policy: Any, max_redirects: int = 5) -> HttpLinkCheckAdapter:
    return HttpLinkCheckAdapter(policy, timeout_seconds=2, max_redirects=max_redirects)


def test_html_fetch_does_not_follow_redirect_to_private(sites) -> None:
    """A public page cannot bounce discovery into an internal host."""
    public, internal = sites
    public.redirects["/go"] = f"{internal.origin}/secret"

    body = _fetcher(loopback_policy(internal.port)).fetch(f"{public.origin}/go")

    assert INTERNAL_MARKER not in body
    assert body == ""
    assert internal.hits == []


def test_html_fetch_follows_allowed_relative_redirect(sites) -> None:
    """Ordinary same-site redirects keep working."""
    public, internal = sites
    public.redirects["/go"] = "/landing#top"
    public.pages["/landing"] = "<html>landed</html>"

    body = _fetcher(loopback_policy(internal.port)).fetch(f"{public.origin}/go")

    assert body == "<html>landed</html>"


def test_redirect_to_another_origin_sends_that_origins_host(sites) -> None:
    """The previous hop's Host header must not travel with the redirect."""
    public, internal = sites
    other = Site("127.0.0.1")
    public.redirects["/go"] = f"{other.origin}/there"
    try:
        _fetcher(loopback_policy(internal.port)).fetch(f"{public.origin}/go")
    finally:
        other.close()

    assert other.hosts == [f"127.0.0.1:{other.port}"]


@pytest.mark.parametrize("location", ["http://[", "http://[not-an-ip]/"])
def test_malformed_redirect_location_fails_without_raising(sites, location: str) -> None:
    """A hostile Location header cannot crash a check."""
    public, internal = sites
    public.redirects["/go"] = location
    policy = loopback_policy(internal.port)

    assert _fetcher(policy).fetch(f"{public.origin}/go") == ""
    result = _checker(policy).check(public.origin, f"{public.origin}/go")

    assert result.status_code == 0
    assert result.error_kind in {"network_failure", "policy_denied"}


def test_header_probe_denies_redirect_to_private(sites) -> None:
    """The header probe reports a terminal denial."""
    public, internal = sites
    public.redirects["/go"] = f"{internal.origin}/secret"
    probe = SimpleHeaderProbeAdapter(loopback_policy(internal.port), timeout_seconds=2)

    with pytest.raises(OutboundOperationError) as caught:
        probe.probe(f"{public.origin}/go")

    assert (caught.value.code, caught.value.retryable) == ("TARGET_DENIED", False)
    assert internal.hits == []


@pytest.mark.parametrize(
    "location",
    [
        METADATA_URL,
        "http://[::ffff:169.254.169.254]/",
        "http://[64:ff9b::a9fe:a9fe]/",
        "http://10.0.0.1/",
        "http://localhost/",
        "//169.254.169.254/latest",
        "file:///etc/passwd",
        "ftp://example.com/",
        "http://user:pass@example.com/",
    ],
)
def test_redirect_to_forbidden_destination_never_connects(
    sites,
    monkeypatch: pytest.MonkeyPatch,
    location: str,
) -> None:
    """Metadata, private, alias, scheme, and userinfo redirects stop at the hop."""
    public, internal = sites
    public.redirects["/go"] = location
    dialled: List[Any] = []
    real_connect = socket.create_connection

    def _record(address: Any, *args: Any) -> socket.socket:
        dialled.append(address)
        return real_connect(address, *args)

    monkeypatch.setattr(socket, "create_connection", _record)
    policy = loopback_policy(internal.port)

    assert _fetcher(policy).fetch(f"{public.origin}/go") == ""
    result = _checker(policy).check(public.origin, f"{public.origin}/go")

    assert result.error_kind == "policy_denied"
    assert set(dialled) == {("127.0.0.1", public.port)}


def test_link_check_records_chain_and_denies_redirect_to_private(sites) -> None:
    """The adapter follows hops itself, so evidence shows where it stopped."""
    public, internal = sites
    public.redirects["/go"] = "/next"
    public.redirects["/next"] = f"{internal.origin}/secret"

    result = _checker(loopback_policy(internal.port)).check(
        public.origin,
        f"{public.origin}/go",
    )

    assert result.error_kind == "policy_denied"
    assert result.status_code == 0
    assert result.redirect_chain == (
        f"{public.origin}/go",
        f"{public.origin}/next",
        f"{internal.origin}/secret",
    )
    assert internal.hits == []


def test_redirect_limit_is_enforced(sites) -> None:
    """A loop stops after the configured number of hops."""
    public, internal = sites
    public.redirects["/loop"] = "/loop"
    policy = loopback_policy(internal.port)
    url = f"{public.origin}/loop"
    probe = SimpleHeaderProbeAdapter(
        policy,
        timeout_seconds=2,
        opener=SafeHttpOpener(ConnectionGuard(policy), max_redirects=2),
    )

    with pytest.raises(OutboundOperationError) as caught:
        probe.probe(url)

    assert caught.value.code == "TOO_MANY_REDIRECTS"
    assert len(public.hits) == 3
    public.hits.clear()
    result = _checker(policy, max_redirects=2).check(public.origin, url)
    assert result.error_kind == "network_failure"
    assert len(public.hits) == 6  # HEAD then GET confirmation, three each


def test_dns_rebinding_after_the_precheck_is_refused(sites) -> None:
    """The answer used to connect is the one policy judged."""
    public, internal = sites
    resolver = TableResolver({"rebind.test": [(PUBLIC_ADDRESS,), ("127.0.0.2",)]})
    policy = loopback_policy(internal.port, resolver)

    body = _fetcher(policy).fetch(f"http://rebind.test:{internal.port}/secret")

    assert body == ""
    assert internal.hits == []


def test_connection_dials_the_approved_address_not_the_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second system lookup that answers private is never consulted."""
    dialled: List[Any] = []

    def _refuse(address: Any, *args: Any) -> None:
        dialled.append(address)
        raise OSError("offline")

    monkeypatch.setattr(socket, "create_connection", _refuse)
    resolver = TableResolver({"rebind.test": [(PUBLIC_ADDRESS,)]})

    assert _fetcher(loopback_policy(1, resolver)).fetch("http://rebind.test/") == ""
    assert dialled == [(PUBLIC_ADDRESS, 80)]


def test_environment_proxy_cannot_bypass_the_guard(
    sites,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A proxy would resolve names itself, so it is ignored."""
    public, internal = sites
    public.pages["/"] = "<html>direct</html>"
    monkeypatch.setenv("http_proxy", internal.origin)

    body = _fetcher(loopback_policy(internal.port)).fetch(f"{public.origin}/")

    assert body == "<html>direct</html>"
    assert internal.hits == []


class _FakeTlsContext:
    verify_mode = ssl.CERT_REQUIRED
    check_hostname = True
    post_handshake_auth = None

    def __init__(self) -> None:
        self.server_hostname = ""

    def set_alpn_protocols(self, protocols: List[str]) -> None:
        pass

    def wrap_socket(self, raw: Any, server_hostname: str) -> Any:
        self.server_hostname = server_hostname
        raise OSError("stop after handshake setup")


def test_https_pins_the_address_and_verifies_the_hostname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pinning must not change the certificate name being verified."""
    from adapters.outbound.network import safe_http

    context = _FakeTlsContext()
    monkeypatch.setattr(safe_http.ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(socket, "create_connection", lambda *args: socket.socket())
    resolver = TableResolver({"secure.test": [(PUBLIC_ADDRESS,)]})

    assert _fetcher(loopback_policy(1, resolver)).fetch("https://secure.test/") == ""
    assert context.server_hostname == "secure.test"


def test_guard_blocks_before_dialling_and_logs_the_code() -> None:
    """Denials are observable without leaking addresses."""
    events: List[Any] = []

    class _Logger:
        def warning(self, event: str, context: Any = None) -> None:
            events.append((event, context))

    guard = ConnectionGuard(loopback_policy(1), _Logger())

    with pytest.raises(TargetBlockedError) as caught:
        guard.connect("http", "169.254.169.254", 80, 1)

    assert caught.value.code == "NON_PUBLIC_ADDRESS"
    assert events[0][0] == "target_policy.connection_blocked"
