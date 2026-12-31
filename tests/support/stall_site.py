"""A loopback site whose chosen paths answer only after a long stall."""

from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from typing import Collection, Iterator, Mapping


_STALL_SECONDS = 6.0


@contextmanager
def stall_site(
    pages: Mapping[str, str],
    stalled: Collection[str] = (),
) -> Iterator[str]:
    """Yield the origin; unknown paths are 404.

    Each `stalled` path hangs on its first request only, so a stall seen by
    planning is not repeated at capture.
    """
    release = Event()
    pending = set(stalled)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            self._respond(True)

        def do_HEAD(self) -> None:
            self._respond(False)

        def _respond(self, include_body: bool) -> None:
            if self.path in pending:
                pending.discard(self.path)
                release.wait(_STALL_SECONDS)
            body = pages.get(self.path, "").encode()
            try:
                self.send_response(200 if self.path in pages else 404)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if include_body:
                    self.wfile.write(body)
            except OSError:
                # The client gave up on a stalled request.
                return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    ).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        release.set()
        server.shutdown()
        server.server_close()
