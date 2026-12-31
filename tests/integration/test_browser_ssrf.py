"""Real-Chromium SSRF regressions against loopback sites (offline)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import socket
from threading import Thread
from typing import Iterator, List, Tuple

import pytest

from adapters.outbound.browser.navigation_guard import NavigationGuard
from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from adapters.outbound.network.connection_guard import ConnectionGuard
from adapters.outbound.network.egress_proxy import EgressProxy
from domain.value_objects.enums import DeviceProfile
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest, BrowserEvidenceResult
from tests.support.ssrf_sites import (
    INTERNAL_MARKER,
    METADATA_URL,
    Site,
    TableResolver,
    loopback_policy,
    public_and_internal,
)


pytest.importorskip("playwright.async_api")
MAX_REDIRECTS = 2


@pytest.fixture()
def sites() -> Iterator[Tuple[Site, Site]]:
    """Serve one allowed and one forbidden loopback site."""
    with public_and_internal() as pair:
        yield pair


def _capture(
    tmp_path: Path,
    url: str,
    internal_port: int,
    resolver: TableResolver = None,
) -> BrowserEvidenceResult:
    guard = ConnectionGuard(loopback_policy(internal_port, resolver))
    proxy = EgressProxy(guard, 5)
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=10_000,
        max_dom_chars=20_000,
        navigation_guard=NavigationGuard(guard, proxy, MAX_REDIRECTS),
    )
    request = BrowserCaptureRequest(
        tenant_id="t",
        run_id="ssrf",
        page_url=url,
        device_profile=DeviceProfile.DESKTOP,
    )

    async def _run() -> BrowserEvidenceResult:
        try:
            return await adapter.capture_page(request)
        finally:
            await adapter.close_run("ssrf")

    try:
        return asyncio.run(_run())
    except OutboundOperationError as exc:
        if "Executable doesn't exist" in (exc.cause_message or ""):
            pytest.skip("Chromium is not installed")
        raise
    finally:
        proxy.close()


def _denied_code(tmp_path: Path, url: str, internal_port: int, resolver=None) -> str:
    with pytest.raises(OutboundOperationError) as caught:
        _capture(tmp_path, url, internal_port, resolver)
    assert caught.value.retryable is False
    return caught.value.code


@pytest.mark.parametrize("kind", ["internal", "metadata", "https_internal"])
def test_navigation_redirect_to_forbidden_target_is_denied(
    tmp_path: Path,
    sites,
    kind: str,
) -> None:
    """Chromium follows redirects itself; the proxy stops the bad hop."""
    public, internal = sites
    public.redirects["/go"] = {
        "internal": f"{internal.origin}/secret",
        "metadata": METADATA_URL,
        "https_internal": f"https://127.0.0.2:{internal.port}/secret",
    }[kind]

    code = _denied_code(tmp_path, f"{public.origin}/go", internal.port)

    assert code == "TARGET_DENIED"
    assert internal.hits == []


@pytest.mark.parametrize(
    "url",
    [METADATA_URL, "file:///etc/passwd", "data:text/html,x", "chrome://version"],
)
def test_direct_forbidden_url_is_denied(tmp_path: Path, sites, url: str) -> None:
    """The capture path itself applies Target Policy before navigating."""
    _, internal = sites

    assert _denied_code(tmp_path, url, internal.port) == "TARGET_DENIED"


def test_rebinding_between_precheck_and_connect_is_denied(tmp_path: Path, sites) -> None:
    """A public answer at pre-check cannot turn private at connect time."""
    _, internal = sites
    resolver = TableResolver({"rebind.test": [("93.184.216.34",), ("127.0.0.2",)]})
    url = f"http://rebind.test:{internal.port}/secret"

    assert _denied_code(tmp_path, url, internal.port, resolver) == "TARGET_DENIED"
    assert internal.hits == []


def test_page_cannot_reach_internal_hosts(tmp_path: Path, sites) -> None:
    """Frames, images, fetch, redirects, and popups are all checked."""
    public, internal = sites
    secret = f"{internal.origin}/secret"
    public.redirects["/bounce"] = secret
    public.pages["/"] = f"""<html><body>
      <iframe src="{secret}"></iframe><iframe src="/bounce"></iframe>
      <img src="{secret}"><script>
      fetch("{secret}", {{mode: "no-cors"}}).catch(() => 0);
      window.open("{secret}");
      </script></body></html>"""

    evidence = _capture(tmp_path, f"{public.origin}/", internal.port)

    assert "/bounce" in public.hits
    assert internal.hits == []
    assert INTERNAL_MARKER not in evidence.dom_summary


def test_redirect_limit_applies_to_navigation(tmp_path: Path, sites) -> None:
    """More hops than configured fail the capture."""
    public, internal = sites
    public.redirects.update({"/1": "/2", "/2": "/3", "/3": "/4"})

    assert _denied_code(tmp_path, f"{public.origin}/1", internal.port) == (
        "TOO_MANY_REDIRECTS"
    )
    assert _capture(tmp_path, f"{public.origin}/2", internal.port).page_url


def test_webrtc_sends_no_direct_udp(tmp_path: Path, sites) -> None:
    """STUN would bypass an HTTP proxy unless Chromium is told not to use UDP."""
    public, internal = sites
    packets: List[int] = []
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.2", 0))
    listener.settimeout(3)

    def _receive() -> None:
        try:
            packets.append(len(listener.recvfrom(2048)[0]))
        except OSError:
            return

    receiver = Thread(target=_receive)
    receiver.start()
    public.pages["/"] = f"""<html><body><script>
      const peer = new RTCPeerConnection(
        {{iceServers: [{{urls: "stun:127.0.0.2:{listener.getsockname()[1]}"}}]}});
      peer.createDataChannel("probe");
      peer.createOffer().then((offer) => peer.setLocalDescription(offer));
      </script></body></html>"""

    _capture(tmp_path, f"{public.origin}/", internal.port)
    receiver.join()
    listener.close()

    assert packets == []
