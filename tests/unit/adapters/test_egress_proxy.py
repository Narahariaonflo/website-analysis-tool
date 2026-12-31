"""Egress proxy: connect-time policy for every browser connection."""

from __future__ import annotations

import socket
from typing import Iterator, Tuple
from urllib.parse import urlsplit

import pytest

from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.egress_proxy import EgressProxy
from tests.support.ssrf_sites import (
    INTERNAL_MARKER,
    Site,
    TableResolver,
    loopback_policy,
    public_and_internal,
)


@pytest.fixture()
def rig() -> Iterator[Tuple[EgressProxy, Site, Site]]:
    """Start a proxy in front of an allowed and a forbidden site."""
    with public_and_internal() as (public, internal):
        resolver = TableResolver({"rebind.test": [("127.0.0.2",)]})
        proxy = EgressProxy(ConnectionGuard(loopback_policy(internal.port, resolver)), 2)
        proxy.start()
        try:
            yield proxy, public, internal
        finally:
            proxy.close()


def _exchange(proxy: EgressProxy, payload: bytes) -> bytes:
    address = urlsplit(proxy.start())
    with socket.create_connection((address.hostname, address.port), 3) as client:
        client.sendall(payload)
        received = b""
        while True:
            chunk = client.recv(4096)
            if not chunk:
                return received
            received += chunk


def _get(url: str) -> bytes:
    host = urlsplit(url).netloc
    return f"GET {url} HTTP/1.1\r\nHost: {host}\r\nProxy-Connection: keep-alive\r\n\r\n".encode()


def test_forwards_allowed_request_and_closes_the_connection(rig) -> None:
    """One checked request per connection."""
    proxy, public, _ = rig
    public.pages["/a?b=1"] = "<html>public</html>"

    reply = _exchange(proxy, _get(f"{public.origin}/a?b=1"))

    assert b"<html>public</html>" in reply
    assert b"Connection: close" in reply
    assert public.hits == ["/a?b=1"]


def test_refused_plain_request_gets_no_synthetic_page(rig) -> None:
    """A proxy error page must not be captured as site evidence."""
    proxy, _, internal = rig

    reply = _exchange(proxy, _get(f"{internal.origin}/secret"))

    assert reply == b""
    assert internal.hits == []
    assert proxy.denial_for(f"{internal.origin}/secret") == "NON_PUBLIC_ADDRESS"


@pytest.mark.parametrize(
    "authority",
    ["169.254.169.254:80", "[::1]:443", "10.0.0.1:443", "rebind.test:443"],
)
def test_refused_tunnel_is_403(rig, authority: str) -> None:
    """CONNECT is judged on the address it would actually dial."""
    proxy, _, _ = rig

    reply = _exchange(proxy, f"CONNECT {authority} HTTP/1.1\r\n\r\n".encode())

    assert reply.startswith(b"HTTP/1.1 403")
    assert proxy.denial_for(f"https://{authority}/")


def test_allowed_tunnel_relays_bytes(rig) -> None:
    """An approved CONNECT is a transparent pipe."""
    proxy, public, _ = rig
    public.pages["/t"] = "<html>tunnelled</html>"
    payload = (
        f"CONNECT 127.0.0.1:{public.port} HTTP/1.1\r\n\r\n"
        "GET /t HTTP/1.0\r\n\r\n"
    ).encode()

    reply = _exchange(proxy, payload)

    assert reply.startswith(b"HTTP/1.1 200 Connection Established")
    assert b"tunnelled" in reply


def test_pipelined_second_request_is_not_forwarded(rig) -> None:
    """Bytes after the first request never reach an upstream unchecked."""
    proxy, public, internal = rig
    payload = _get(f"{public.origin}/first") + _get(f"{internal.origin}/secret")

    try:
        reply = _exchange(proxy, payload)
    except ConnectionResetError:
        reply = b""

    assert INTERNAL_MARKER.encode() not in reply
    assert internal.hits == []
    assert public.hits == ["/first"]


def test_chunked_request_body_is_refused(rig) -> None:
    """Only length-delimited bodies are forwarded."""
    proxy, public, _ = rig
    payload = (
        f"POST {public.origin}/u HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
    ).encode()

    try:
        reply = _exchange(proxy, payload)
    except ConnectionResetError:
        reply = b""

    assert reply == b""
    assert public.hits == []


@pytest.mark.parametrize(
    "request_line",
    [b"GET /origin-form HTTP/1.1", b"GET file:///etc/passwd HTTP/1.1", b"garbage"],
)
def test_malformed_requests_are_dropped(rig, request_line: bytes) -> None:
    """Only CONNECT and absolute http:// targets are served."""
    proxy, _, _ = rig

    assert _exchange(proxy, request_line + b"\r\n\r\n") == b""
