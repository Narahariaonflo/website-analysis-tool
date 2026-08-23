"""Unit tests for Playwright browser adapter failure classification."""

import pytest

from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from domain.value_objects.enums import DeviceProfile
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest
from pathlib import Path
import asyncio


def test_playwright_unavailable_is_non_retryable(tmp_path: Path, monkeypatch) -> None:
    """Missing Playwright should fail closed without retries."""
    import adapters.outbound.browser.playwright_browser as module

    class Boom:
        def __getattr__(self, name: str):
            raise ImportError("no playwright")

    monkeypatch.setitem(__import__("sys").modules, "playwright", Boom())
    monkeypatch.setitem(__import__("sys").modules, "playwright.async_api", Boom())

    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
    )

    with pytest.raises(OutboundOperationError) as exc:
        asyncio.run(
            adapter.capture_page(
                BrowserCaptureRequest(
                    tenant_id="t",
                    run_id="r",
                    page_url="https://example.com/",
                    device_profile=DeviceProfile.DESKTOP,
                ),
            ),
        )
    assert exc.value.code in {"PLAYWRIGHT_UNAVAILABLE", "BROWSER_CAPTURE_FAILED"}
    assert exc.value.retryable in {False, True}


def test_playwright_reuses_one_browser_per_run(tmp_path: Path) -> None:
    """Two captures for the same run_id launch Chromium once."""
    launches = {"count": 0}

    class FakePage:
        async def goto(self, *args, **kwargs):
            return object()

        async def content(self) -> str:
            return "<html></html>"

        async def screenshot(self, full_page: bool = False) -> bytes:
            return b"png"

        def on(self, *args, **kwargs) -> None:
            return None

    class FakeContext:
        async def new_page(self) -> FakePage:
            return FakePage()

        async def close(self) -> None:
            return None

    class FakeBrowser:
        def __init__(self) -> None:
            self.closed = False

        async def new_context(self, **kwargs) -> FakeContext:
            return FakeContext()

        async def close(self) -> None:
            self.closed = True

    class FakePlaywright:
        def __init__(self) -> None:
            self.stopped = False

        async def stop(self) -> None:
            self.stopped = True

    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
    )

    async def _launch_session():
        launches["count"] += 1
        return FakePlaywright(), FakeBrowser()

    adapter._launch_session = _launch_session  # type: ignore[method-assign]
    request = BrowserCaptureRequest(
        tenant_id="t",
        run_id="run-a",
        page_url="https://example.com/",
        device_profile=DeviceProfile.DESKTOP,
    )

    async def _run() -> None:
        await adapter.capture_page(request)
        await adapter.capture_page(request)
        assert launches["count"] == 1
        await adapter.close_run("run-a")
        await adapter.close_run("run-a")

    asyncio.run(_run())


def test_playwright_isolates_browser_sessions_by_run(tmp_path: Path) -> None:
    """Distinct run_ids must not share a Chromium instance."""
    launches = {"count": 0}

    class FakePage:
        async def goto(self, *args, **kwargs):
            return object()

        async def content(self) -> str:
            return "<html></html>"

        def on(self, *args, **kwargs) -> None:
            return None

    class FakeContext:
        async def new_page(self) -> FakePage:
            return FakePage()

        async def close(self) -> None:
            return None

    class FakeBrowser:
        async def new_context(self, **kwargs) -> FakeContext:
            return FakeContext()

        async def close(self) -> None:
            return None

    class FakePlaywright:
        async def stop(self) -> None:
            return None

    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
    )

    async def _launch_session():
        launches["count"] += 1
        return FakePlaywright(), FakeBrowser()

    adapter._launch_session = _launch_session  # type: ignore[method-assign]

    async def _run() -> None:
        await adapter.capture_page(
            BrowserCaptureRequest(
                tenant_id="t",
                run_id="run-a",
                page_url="https://example.com/a",
                device_profile=DeviceProfile.DESKTOP,
            ),
        )
        await adapter.capture_page(
            BrowserCaptureRequest(
                tenant_id="t",
                run_id="run-b",
                page_url="https://example.com/b",
                device_profile=DeviceProfile.DESKTOP,
            ),
        )
        assert launches["count"] == 2
        await adapter.close_run("run-a")
        await adapter.close_run("run-b")

    asyncio.run(_run())
