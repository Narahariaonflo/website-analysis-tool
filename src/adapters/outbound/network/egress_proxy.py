"""Loopback forward proxy that applies Target Policy to every browser connection."""

from __future__ import annotations

from collections import OrderedDict
from socketserver import BaseRequestHandler, ThreadingTCPServer
import socket
from threading import Lock, Thread
from typing import Optional, Tuple
from urllib.parse import urlsplit

from adapters.outbound.network.connection_guard import (
    ConnectionGuard,
    TargetBlockedError,
)
from adapters.outbound.network.proxy_relay import (
    read_head,
    relay,
    relay_response_head,
    rewrite_request_head,
)


_BIND_HOST = "127.0.0.1"
_MAX_DENIALS = 256
_DEFAULT_PORTS = {"http": 80, "ws": 80, "https": 443, "wss": 443}
_TUNNEL_OK = b"HTTP/1.1 200 Connection Established\r\n\r\n"
_TUNNEL_DENIED = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"
_TUNNEL_FAILED = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n"


class _Server(ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 128


class EgressProxy:
    """Resolve, check, and pin each CONNECT tunnel or plain-HTTP request.

    Chromium does its own DNS and follows redirects itself, so this is the
    only place where those connections can be validated at connect time.
    """

    def __init__(self, guard: ConnectionGuard, timeout_seconds: float) -> None:
        """Store the guard and the connect/idle timeout."""
        self._guard = guard
        self._timeout_seconds = timeout_seconds
        self._lock = Lock()
        self._server: Optional[_Server] = None
        self._denials: "OrderedDict[Tuple[str, int], str]" = OrderedDict()

    def start(self) -> str:
        """Start once on an ephemeral loopback port and return the proxy URL."""
        with self._lock:
            if self._server is None:
                proxy = self

                class Handler(BaseRequestHandler):
                    def handle(self) -> None:
                        proxy._serve(self.request)

                self._server = _Server((_BIND_HOST, 0), Handler)
                Thread(target=self._server.serve_forever, daemon=True).start()
            return f"http://{_BIND_HOST}:{self._server.server_address[1]}"

    def close(self) -> None:
        """Stop accepting connections."""
        with self._lock:
            server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    def denial_for(self, url: str) -> Optional[str]:
        """Return the policy code if the last connection to this origin was refused."""
        try:
            parts = urlsplit(url)
            port = parts.port or _DEFAULT_PORTS.get(parts.scheme.lower(), 0)
        except ValueError:
            return None
        with self._lock:
            return self._denials.get(((parts.hostname or "").lower(), port))

    def _record(self, host: str, port: int, code: Optional[str]) -> None:
        key = (host.lower(), port)
        with self._lock:
            self._denials.pop(key, None)
            if code is not None:
                self._denials[key] = code
            while len(self._denials) > _MAX_DENIALS:
                self._denials.popitem(last=False)

    def _serve(self, client: socket.socket) -> None:
        """Handle one client connection; any protocol or network fault closes it."""
        client.settimeout(self._timeout_seconds)
        try:
            head, rest = read_head(client)
            method, target = head.split(b"\r\n", 1)[0].decode("ascii").split(" ")[:2]
            tunnel = method == "CONNECT"
            parts = urlsplit(f"//{target}" if tunnel else target)
            if not tunnel and parts.scheme != "http":
                return
            host, port = parts.hostname, parts.port or (None if tunnel else 80)
            if not host or not port:
                return
            upstream = self._open(client, "https" if tunnel else "http", host, port, tunnel)
            if upstream is None:
                return
            with upstream:
                upstream.settimeout(self._timeout_seconds)
                if tunnel:
                    client.sendall(_TUNNEL_OK)
                    upstream.sendall(rest)
                    relay(client, upstream, self._timeout_seconds, None)
                    return
                request_head, body_length = rewrite_request_head(head, parts)
                upstream.sendall(request_head + rest[:body_length])
                relay_response_head(upstream, client)
                relay(client, upstream, self._timeout_seconds, max(0, body_length - len(rest)))
        except (OSError, ValueError):
            return

    def _open(
        self,
        client: socket.socket,
        scheme: str,
        host: str,
        port: int,
        tunnel: bool,
    ) -> Optional[socket.socket]:
        """Connect through the guard; plain HTTP failures get no response body.

        A synthetic error page would be captured as if it were the target site.
        """
        try:
            upstream = self._guard.connect(scheme, host, port, self._timeout_seconds)
        except TargetBlockedError as exc:
            self._record(host, port, exc.code)
            if tunnel:
                client.sendall(_TUNNEL_DENIED)
            return None
        except OSError:
            if tunnel:
                client.sendall(_TUNNEL_FAILED)
            return None
        self._record(host, port, None)
        return upstream
