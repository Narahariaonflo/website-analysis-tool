"""Deadline and redirect bounds of the document fetcher."""

from __future__ import annotations

import pytest

from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.http_document_fetcher import HttpDocumentFetcher
from ports.outbound.document_fetch import FETCH_FAILED, TOO_MANY_REDIRECTS
from ports.outbound.errors import OutboundOperationError
from tests.support.ssrf_sites import loopback_policy


class _Drip:
    """A response that never finishes and takes a second per byte."""

    status = 200
    length = None

    def __init__(self) -> None:
        self.now = 0.0

    def __enter__(self) -> "_Drip":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def read1(self, _size: int) -> bytes:
        self.now += 1.0
        return b"x"


class _AllowGuard:
    def check_url(self, url: str) -> None:
        return None


def test_slow_drip_is_cut_at_the_deadline() -> None:
    """Per-socket timeouts alone would never end this read."""
    drip = _Drip()
    fetcher = HttpDocumentFetcher(
        _AllowGuard(),
        "orca",
        timeout_seconds=5,
        max_redirects=0,
        opener=lambda _request, timeout: drip,
        clock=lambda: drip.now,
    )
    with pytest.raises(OutboundOperationError) as raised:
        fetcher.fetch("http://example.com/robots.txt", 1_000, lambda _url: True)
    assert raised.value.code == FETCH_FAILED
    assert raised.value.retryable
    assert drip.now <= 7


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
