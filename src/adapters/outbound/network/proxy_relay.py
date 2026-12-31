"""Byte relay and HTTP/1.1 head handling for the egress proxy."""

from __future__ import annotations

import selectors
import socket
from typing import Optional, Tuple
from urllib.parse import SplitResult


_CHUNK_BYTES = 65536
_MAX_HEAD_BYTES = 65536
_HEAD_END = b"\r\n\r\n"
_HOP_HEADERS = {b"connection", b"proxy-connection", b"keep-alive", b"proxy-authorization"}


def read_head(source: socket.socket, buffered: bytes = b"") -> Tuple[bytes, bytes]:
    """Read one bounded HTTP head and return it with any extra bytes."""
    data = buffered
    while _HEAD_END not in data:
        chunk = source.recv(_CHUNK_BYTES)
        if not chunk or len(data) + len(chunk) > _MAX_HEAD_BYTES + _CHUNK_BYTES:
            raise ValueError("incomplete or oversized HTTP head")
        data += chunk
    head, rest = data.split(_HEAD_END, 1)
    if len(head) > _MAX_HEAD_BYTES:
        raise ValueError("oversized HTTP head")
    return head, rest


def _end_to_end_headers(lines: list) -> list:
    """Drop hop-by-hop headers and force one exchange per connection."""
    kept = [
        line for line in lines
        if line.split(b":", 1)[0].strip().lower() not in _HOP_HEADERS
    ]
    return kept + [b"Connection: close"]


def rewrite_request_head(head: bytes, target: SplitResult) -> Tuple[bytes, int]:
    """Convert a proxy request to origin form; return it and the body length."""
    request_line, *headers = head.split(b"\r\n")
    method, _, version = request_line.split(b" ")
    path = (target.path or "/") + (f"?{target.query}" if target.query else "")
    body_length = 0
    for line in headers:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"transfer-encoding":
            raise ValueError("chunked request bodies are not forwarded")
        if name.strip().lower() == b"content-length":
            body_length = int(value.strip())
    lines = [b" ".join((method, path.encode("ascii"), version))]
    return b"\r\n".join(lines + _end_to_end_headers(headers)) + _HEAD_END, body_length


def relay_response_head(upstream: socket.socket, client: socket.socket) -> None:
    """Forward the response head, telling the browser not to reuse the connection.

    Reuse would send the next request to this upstream without a policy check.
    """
    buffered = b""
    while True:
        head, buffered = read_head(upstream, buffered)
        status_line, *headers = head.split(b"\r\n")
        if status_line.partition(b" ")[2].startswith(b"1"):
            client.sendall(head + _HEAD_END)
            continue
        lines = [status_line] + _end_to_end_headers(headers)
        client.sendall(b"\r\n".join(lines) + _HEAD_END + buffered)
        return


def relay(
    client: socket.socket,
    upstream: socket.socket,
    idle_timeout_seconds: float,
    client_byte_budget: Optional[int],
) -> None:
    """Copy bytes until either side closes or both stay idle.

    `None` forwards everything the client sends (tunnel); a number forwards
    only that many remaining request-body bytes and discards the rest.
    """
    budget = client_byte_budget
    with selectors.DefaultSelector() as selector:
        selector.register(client, selectors.EVENT_READ, upstream)
        selector.register(upstream, selectors.EVENT_READ, client)
        while True:
            ready = selector.select(idle_timeout_seconds)
            if not ready:
                return
            for key, _ in ready:
                chunk = key.fileobj.recv(_CHUNK_BYTES)
                if not chunk:
                    return
                if key.fileobj is client and budget is not None:
                    chunk, budget = chunk[:budget], max(0, budget - len(chunk))
                if chunk:
                    key.data.sendall(chunk)
