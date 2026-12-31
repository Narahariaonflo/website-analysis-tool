"""A raw server that sends part of a response and then trickles bytes."""

from __future__ import annotations

from contextlib import contextmanager
import socket
from threading import Event, Thread
from typing import Iterator


_DRIP_INTERVAL_SECONDS = 0.2
_MAX_DRIPS = 40


@contextmanager
def drip_server(prefix: bytes) -> Iterator[str]:
    """Yield the origin of a one-request server that never finishes quickly."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    stop = Event()

    def _serve() -> None:
        connection, _address = listener.accept()
        with connection:
            connection.recv(4096)
            try:
                connection.sendall(prefix)
                for _ in range(_MAX_DRIPS):
                    if stop.wait(_DRIP_INTERVAL_SECONDS):
                        return
                    connection.sendall(b"a")
            except OSError:
                return

    Thread(target=_serve, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        stop.set()
        listener.close()
