"""Two loopback sites: one the test policy allows and one it must never reach."""

from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Dict, Iterator, List, Tuple, Union

import pytest

from application.policy_services.target_policy import TargetPolicyService


METADATA_URL = "http://169.254.169.254/latest/meta-data/"
INTERNAL_MARKER = "INTERNAL-ONLY-CONTENT"
# Loopback mode exempts only 127.0.0.1, so 127.0.0.2 is a non-public target.
_INTERNAL_HOST = "127.0.0.2"


class TableResolver:
    """Answer names from a table; IP literals resolve to themselves."""

    def __init__(self, answers: Dict[str, List[Tuple[str, ...]]] = None) -> None:
        """Each name yields its answers in order and repeats the last one."""
        self._answers = {name: list(values) for name, values in (answers or {}).items()}

    def resolve(self, hostname: str, port: int) -> Tuple[str, ...]:
        """Return the next configured answer."""
        queue = self._answers.get(hostname)
        if queue is None:
            return (hostname,)
        return queue.pop(0) if len(queue) > 1 else queue[0]


class Site:
    """A recording HTTP server whose routes are set by the test."""

    def __init__(self, host: str) -> None:
        """Bind an ephemeral port on `host` and start serving."""
        self.hits: List[str] = []
        self.gets: List[str] = []
        self.hosts: List[str] = []
        self.pages: Dict[str, Union[str, bytes]] = {}
        self.statuses: Dict[str, int] = {}
        self.agents: List[str] = []
        self.redirects: Dict[str, str] = {}
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                site.gets.append(self.path)
                self._respond(True)

            def do_HEAD(self) -> None:
                self._respond(False)

            def _respond(self, include_body: bool) -> None:
                site.hits.append(self.path)
                site.hosts.append(self.headers.get("Host", ""))
                site.agents.append(self.headers.get("User-Agent", ""))
                location = site.redirects.get(self.path)
                page = site.pages.get(self.path, "<html>ok</html>")
                body = page.encode() if isinstance(page, str) else page
                status = site.statuses.get(self.path, 200)
                self.send_response(302 if location else status)
                if location:
                    self.send_header("Location", location)
                    body = b""
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if include_body:
                    self.wfile.write(body)

        self._server = ThreadingHTTPServer((host, 0), Handler)
        self.port = self._server.server_address[1]
        self.origin = f"http://{host}:{self.port}"
        Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        ).start()

    def close(self) -> None:
        """Stop serving."""
        self._server.shutdown()
        self._server.server_close()


@contextmanager
def public_and_internal() -> Iterator[Tuple[Site, Site]]:
    """Yield the allowed site and the forbidden one."""
    try:
        internal = Site(_INTERNAL_HOST)
    except OSError:
        pytest.skip(f"cannot bind {_INTERNAL_HOST}; only Linux routes it by default")
    public = Site("127.0.0.1")
    internal.pages["/secret"] = f"<html>{INTERNAL_MARKER}</html>"
    try:
        yield public, internal
    finally:
        public.close()
        internal.close()


def loopback_policy(
    internal_port: int,
    resolver: TableResolver = None,
) -> TargetPolicyService:
    """Real policy whose only denial reason for the internal site is its address."""
    return TargetPolicyService(
        resolver=resolver or TableResolver(),
        allowed_ports=(80, 443, internal_port),
        denied_domains=(),
        max_url_length_bytes=2048,
        allow_loopback_targets=True,
    )
