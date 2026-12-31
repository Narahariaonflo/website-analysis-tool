"""Deadline and redirect bounds of the document fetcher."""

from __future__ import annotations

import time

import pytest

from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.http_document_fetcher import HttpDocumentFetcher
from ports.outbound.document_fetch import FETCH_FAILED, TOO_MANY_REDIRECTS
from ports.outbound.errors import OutboundOperationError
from tests.support.drip_server import drip_server
from tests.support.ssrf_sites import loopback_policy


@pytest.mark.parametrize(
    "prefix",
    [
        b"HTTP/1.1 200 OK\r\nX-Slow: ",
        b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n",
        b"HTTP/1.1 404 Not Found\r\nX-Slow: ",
        b"HTTP/1.1 ",
        b"HTTP/1.1 100 Continue\r\n\r\n" * 3 + b"HTTP/1.1 ",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\nX: ",
    ],
    ids=[
        "headers",
        "sized-body",
        "unsized-body",
        "error-headers",
        "status-line",
        "interim-responses",
        "chunked-trailer",
    ],
)
def test_one_deadline_covers_headers_and_body(prefix: bytes) -> None:
    """A trickling server is cut off, never read as a complete document."""
    fetcher = HttpDocumentFetcher(
        ConnectionGuard(loopback_policy(1)),
        "orca",
        timeout_seconds=1,
        max_redirects=0,
    )
    started = time.monotonic()

    with drip_server(prefix) as origin, pytest.raises(OutboundOperationError) as raised:
        fetcher.fetch(f"{origin}/robots.txt", 1_000, lambda _url: True)

    assert raised.value.code == FETCH_FAILED
    assert raised.value.retryable
    assert time.monotonic() - started < 3


def test_redirect_loop_is_bounded(bare_sites) -> None:
    """Too many hops is terminal, not retried."""
    public, internal = bare_sites
    public.redirects["/loop"] = "/loop"
    fetcher = HttpDocumentFetcher(
        ConnectionGuard(loopback_policy(internal.port)),
        "orca",
        timeout_seconds=2,
        max_redirects=2,
    )
    with pytest.raises(OutboundOperationError) as raised:
        fetcher.fetch(f"{public.origin}/loop", 1_000, lambda _url: True)
    assert raised.value.code == TOO_MANY_REDIRECTS
    assert not raised.value.retryable
    assert public.hits == ["/loop"] * 3
