"""One deadline bounds a whole fetch: DNS, connects, redirects, and headers."""

from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
from threading import Thread
import time
from typing import Callable, Iterator, List, Mapping

import pytest

from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.http_document_fetcher import HttpDocumentFetcher
from adapters.outbound.network.http_html_fetcher import HttpHtmlFetcher
from adapters.outbound.network.http_link_check import HttpLinkCheckAdapter
from adapters.outbound.network.simple_header_probe import SimpleHeaderProbeAdapter
from ports.outbound.errors import OutboundOperationError
from tests.support.drip_server import drip_server
from tests.support.network_stalls import (
    PUBLIC_ADDRESSES,
    STALL_SECONDS,
    ConnectRecorder,
    StallingResolver,
)
from tests.support.ssrf_sites import loopback_policy


_SLOW_HEADERS = [b"HTTP/1.1 200 OK", b"HTTP/1.1 200 OK\r\nX-Slow: "]
_SLOW_NAME = "http://slow.test/"


@contextmanager
def _slow_site(
    delay: float,
    redirects: Mapping[str, str] = {},
    head_status: int = 200,
    silent_methods: tuple = (),
) -> Iterator[tuple]:
    """Each response waits `delay`: under the socket timeout, over it in total."""
    methods: List[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            self._respond(200)

        def do_HEAD(self) -> None:
            self._respond(head_status)

        def _respond(self, status: int) -> None:
            methods.append(self.command)
            time.sleep(STALL_SECONDS if self.command in silent_methods else delay)
            location = redirects.get(self.path)
            try:
                self.send_response(302 if location else status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except OSError:
                return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", methods
    finally:
        server.shutdown()
        server.server_close()


def _probe(policy, timeout: int = 1) -> SimpleHeaderProbeAdapter:
    return SimpleHeaderProbeAdapter(policy, timeout_seconds=timeout)


def _checker(policy, timeout: int = 1) -> HttpLinkCheckAdapter:
    return HttpLinkCheckAdapter(policy, timeout_seconds=timeout, max_redirects=5)


def _timed(operation: Callable[[], object]) -> tuple:
    started = time.monotonic()
    try:
        outcome = operation()
    except OutboundOperationError as exc:
        outcome = (exc.code, exc.retryable)
    return outcome, time.monotonic() - started


@pytest.mark.parametrize("prefix", _SLOW_HEADERS, ids=["status-line", "headers"])
def test_trickled_header_probe_is_cut_at_the_deadline(prefix: bytes) -> None:
    """Partial headers are a failure, never evidence about the page."""
    with drip_server(prefix) as origin:
        outcome, elapsed = _timed(lambda: _probe(loopback_policy(1)).probe(f"{origin}/"))

    assert outcome == ("HEADER_PROBE_FAILED", True)
    assert elapsed < 2.5


@pytest.mark.parametrize("prefix", _SLOW_HEADERS, ids=["status-line", "headers"])
def test_trickled_link_check_is_cut_at_the_deadline(prefix: bytes) -> None:
    """HEAD and the GET confirmation do not each get a fresh budget."""
    with drip_server(prefix) as origin:
        result, elapsed = _timed(
            lambda: _checker(loopback_policy(1)).check(origin, f"{origin}/"),
        )

    assert (result.status_code, result.error_kind) == (0, "network_failure")
    assert elapsed < 2.5


def test_link_check_shares_one_budget_between_head_and_get() -> None:
    """A slow HEAD 404 leaves GET only what is left, so nothing is confirmed."""
    with _slow_site(1.2, head_status=404) as (origin, methods):
        result, elapsed = _timed(
            lambda: _checker(loopback_policy(1), 2).check(origin, f"{origin}/"),
        )

    assert methods == ["HEAD", "GET"]
    assert (result.status_code, result.error_kind) == (0, "network_failure")
    assert elapsed < 2.35


def test_silent_head_still_leaves_time_for_get_to_confirm() -> None:
    """A server that never answers HEAD must not turn a working link into a failure."""
    with _slow_site(0.0, silent_methods=("HEAD",)) as (origin, methods):
        result, elapsed = _timed(
            lambda: _checker(loopback_policy(1), 2).check(origin, f"{origin}/"),
        )

    assert methods == ["HEAD", "GET"]
    assert (result.status_code, result.probe_method) == (200, "GET")
    assert elapsed < 2.5


def test_header_probe_shares_one_budget_across_redirects() -> None:
    """Hops that are each fast enough cannot add up past the deadline."""
    chain = {"/a": "/b", "/b": "/c", "/c": "/d"}
    with _slow_site(0.5, redirects=chain) as (origin, _methods):
        outcome, elapsed = _timed(
            lambda: _probe(loopback_policy(1)).probe(f"{origin}/a"),
        )

    assert outcome == ("HEADER_PROBE_FAILED", True)
    assert elapsed < 1.5


def _document_fetch(policy) -> object:
    fetcher = HttpDocumentFetcher(ConnectionGuard(policy), "t", 1, 5)
    return fetcher.fetch(_SLOW_NAME, 100, lambda _url: True)


_DNS_PATHS = {
    "header-probe": lambda policy: _probe(policy).probe(_SLOW_NAME),
    "link-check": lambda policy: _checker(policy).check(_SLOW_NAME, _SLOW_NAME),
    "html-fetch": lambda policy: HttpHtmlFetcher(policy, 1, 100).fetch(_SLOW_NAME),
    "document-fetch": _document_fetch,
}


@pytest.mark.parametrize("path", _DNS_PATHS.values(), ids=_DNS_PATHS)
def test_hung_dns_lookup_is_inside_the_fetch_deadline(path) -> None:
    """A resolver that never answers cannot hold the caller."""
    resolver = StallingResolver()
    try:
        _outcome, elapsed = _timed(lambda: path(loopback_policy(1, resolver)))
    finally:
        resolver.release.set()

    assert elapsed < 2.5


def test_connect_attempts_share_the_fetch_deadline(monkeypatch) -> None:
    """Every address together gets one budget, not one each."""
    recorder = ConnectRecorder()
    monkeypatch.setattr(socket, "create_connection", recorder)
    policy = loopback_policy(1, StallingResolver(99, {"many.test": PUBLIC_ADDRESSES}))

    _outcome, elapsed = _timed(lambda: _probe(policy).probe("http://many.test/"))

    assert elapsed < 2.0
    assert max(recorder.timeouts) <= 1.0


def test_blackholed_first_address_does_not_starve_the_next(monkeypatch) -> None:
    """Part of the budget is kept back for the remaining addresses."""
    silent, working = PUBLIC_ADDRESSES[:2]
    with _slow_site(0.0) as (origin, _methods):
        port = int(origin.rsplit(":", 1)[1])
        recorder = ConnectRecorder({working: ("127.0.0.1", port)})
        monkeypatch.setattr(socket, "create_connection", recorder)
        policy = loopback_policy(
            1,
            StallingResolver(99, {"two.test": (silent, working)}),
        )

        result, elapsed = _timed(lambda: _probe(policy, 4).probe("http://two.test/"))

    assert result.status_code == 200
    assert recorder.addresses == [silent, working]
    assert elapsed < 3.5
