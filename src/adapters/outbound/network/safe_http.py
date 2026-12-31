"""urllib opener with pinned connections and policy-checked redirects."""

from __future__ import annotations

from functools import partial
from http.client import HTTPConnection, HTTPSConnection
import ssl
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import (
    HTTPDefaultErrorHandler,
    HTTPErrorProcessor,
    HTTPHandler,
    HTTPSHandler,
    OpenerDirector,
    Request,
    UnknownHandler,
)

from adapters.outbound.network.connection_guard import ConnectionGuard


DEFAULT_MAX_REDIRECTS = 5


class TooManyRedirectsError(URLError):
    """The configured redirect limit was reached."""

    def __init__(self) -> None:
        """Expose a stable reason string."""
        super().__init__("TOO_MANY_REDIRECTS")


class _PinnedHTTPConnection(HTTPConnection):
    """Plain HTTP connection that dials only through the guard."""

    def __init__(self, host: str, guard: ConnectionGuard, **kwargs: Any) -> None:
        super().__init__(host, **kwargs)
        self._guard = guard

    def connect(self) -> None:
        self.sock = self._guard.connect("http", self.host, self.port, self.timeout)


class _PinnedHTTPSConnection(HTTPSConnection):
    """TLS connection to the pinned address, verified against the hostname."""

    def __init__(
        self,
        host: str,
        guard: ConnectionGuard,
        tls: ssl.SSLContext,
        **kwargs: Any,
    ) -> None:
        super().__init__(host, context=tls, **kwargs)
        self._guard = guard
        self._tls = tls

    def connect(self) -> None:
        raw = self._guard.connect("https", self.host, self.port, self.timeout)
        try:
            self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class _PinnedHTTPHandler(HTTPHandler):
    def __init__(self, guard: ConnectionGuard) -> None:
        super().__init__()
        self._guard = guard

    def http_open(self, req: Request) -> Any:
        return self.do_open(partial(_PinnedHTTPConnection, guard=self._guard), req)


class _PinnedHTTPSHandler(HTTPSHandler):
    def __init__(self, guard: ConnectionGuard) -> None:
        super().__init__()
        self._guard = guard
        self._tls = ssl.create_default_context()
        self._tls.set_alpn_protocols(["http/1.1"])

    def https_open(self, req: Request) -> Any:
        connection = partial(_PinnedHTTPSConnection, guard=self._guard, tls=self._tls)
        return self.do_open(connection, req)


class SafeHttpOpener:
    """`urlopen` replacement that applies Target Policy to every connection.

    Only HTTP(S) handlers are installed: no file/ftp/data schemes, no
    environment proxy (it would resolve DNS outside the guard), and no
    automatic redirects.
    """

    def __init__(self, guard: ConnectionGuard, max_redirects: int = 0) -> None:
        """Follow at most `max_redirects`; zero surfaces the 3xx as HTTPError."""
        self._guard = guard
        self._max_redirects = max_redirects
        self._director = OpenerDirector()
        for handler in (
            UnknownHandler(),
            HTTPDefaultErrorHandler(),
            HTTPErrorProcessor(),
            _PinnedHTTPHandler(guard),
            _PinnedHTTPSHandler(guard),
        ):
            self._director.add_handler(handler)

    def __call__(self, request: Request, timeout: float) -> Any:
        """Open a request, re-checking policy before each redirect hop."""
        current = request
        for _ in range(self._max_redirects + 1):
            try:
                return self._director.open(current, timeout=timeout)
            except HTTPError as exc:
                location = exc.headers.get("Location") if exc.headers else None
                if not self._max_redirects or not 300 <= exc.code < 400 or not location:
                    raise
                exc.close()
                target = urljoin(current.full_url, location)
                self._guard.check_url(target)
                current = Request(
                    target,
                    # Not header_items(): that includes the previous hop's Host.
                    headers=dict(current.headers),
                    method=current.get_method(),
                )
        raise TooManyRedirectsError()
