"""Local HTTP server for versioned fixture websites."""

from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Type


_SITES_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "sites"


class FixtureRequestHandler(SimpleHTTPRequestHandler):
    """Serve fixture files plus deterministic 404/redirect routes."""

    def log_message(self, format: str, *args: object) -> None:
        """Keep acceptance runs quiet."""

    def do_GET(self) -> None:
        """Serve fixture HTML or a special test route."""
        if self._handle_special(include_body=True):
            return
        super().do_GET()

    def do_HEAD(self) -> None:
        """Support link-check HEAD probes against fixture routes."""
        if self._handle_special(include_body=False):
            return
        super().do_HEAD()

    def _handle_special(self, include_body: bool) -> bool:
        """Return True when a synthetic fixture route was handled."""
        path = self.path.split("?", 1)[0].rstrip("/")
        if path.endswith("/links/missing"):
            self.send_error(404, "fixture missing link")
            return True
        if path.endswith("/links/redirect"):
            self.send_response(302)
            self.send_header("Location", "/links/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            if include_body:
                return True
            return True
        return False


class FixtureSiteServer:
    """Background HTTP server bound to loopback for acceptance tests."""

    def __init__(self, root: Path = _SITES_ROOT) -> None:
        """Create an unbound server for the fixture root."""
        handler: Type[SimpleHTTPRequestHandler] = partial(  # type: ignore[assignment]
            FixtureRequestHandler,
            directory=str(root),
        )
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = Thread(target=self._server.serve_forever, daemon=True)

    @property
    def origin(self) -> str:
        """Return the loopback origin for this server."""
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def url_for(self, fixture_name: str) -> str:
        """Return the index URL for a named fixture site."""
        return f"{self.origin}/{fixture_name}/"

    def start(self) -> None:
        """Start serving fixture files."""
        self._thread.start()

    def stop(self) -> None:
        """Stop the background server."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)
