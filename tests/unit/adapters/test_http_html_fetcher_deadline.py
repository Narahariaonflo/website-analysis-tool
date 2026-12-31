"""The discovery HTML fetch has one deadline across headers and body."""

from __future__ import annotations

import time

import pytest

from adapters.outbound.network.http_html_fetcher import HttpHtmlFetcher
from tests.support.drip_server import drip_server
from tests.support.ssrf_sites import loopback_policy


@pytest.mark.parametrize(
    "prefix",
    [
        b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n<a href='/x'>",
        b"HTTP/1.1 200 OK\r\n\r\n<a href='/x'>",
        b"HTTP/1.1 200 OK\r\nX-Slow: ",
        b"HTTP/1.1 200 OK",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3e8\r\n<a>",
    ],
    ids=["sized-body", "unsized-body", "headers", "status-line", "chunked-body"],
)
def test_trickled_response_is_cut_at_the_deadline(prefix: bytes) -> None:
    """A byte every few hundred ms must not restart the time budget."""
    fetcher = HttpHtmlFetcher(loopback_policy(1), timeout_seconds=1, max_bytes=10_000)
    started = time.monotonic()

    with drip_server(prefix) as origin:
        # loopback_policy admits any port on 127.0.0.1 in loopback mode.
        body = fetcher.fetch(f"{origin}/")

    assert body == ""
    assert time.monotonic() - started < 3
