"""A failed or cancelled `chromium.launch` must not leave its Playwright driver."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from domain.value_objects.enums import DeviceProfile
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest
from tests.support.recording_logger import RecordingLogger
from tests.support.open_navigation import open_navigation_guard

playwright_api = pytest.importorskip("playwright.async_api")


class _Driver:
    """Stand in for a started Playwright driver whose Chromium launch raises."""

    def __init__(self, failure: BaseException) -> None:
        self._failure = failure
        self.stopped = False
        self.chromium = self

    async def start(self) -> "_Driver":
        return self

    async def launch(self, **kwargs: Any) -> object:
        raise self._failure

    async def stop(self) -> None:
        self.stopped = True


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (RuntimeError("executable missing"), OutboundOperationError),
        (asyncio.CancelledError(), asyncio.CancelledError),
    ],
)
def test_unfinished_launch_stops_the_driver(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
    raised: type,
) -> None:
    """Both a launch error and a cancelled launch stop the started driver."""
    driver = _Driver(failure)
    monkeypatch.setattr(playwright_api, "async_playwright", lambda: driver)
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
        navigation_guard=open_navigation_guard(),
        logger=RecordingLogger(),
    )
    request = BrowserCaptureRequest(
        tenant_id="tenant-a",
        run_id="run-a",
        page_url="https://example.com/",
        device_profile=DeviceProfile.DESKTOP,
    )

    async def _scenario() -> None:
        with pytest.raises(raised):
            await adapter.capture_page(request)
        await adapter.close_run("run-a")

    asyncio.run(_scenario())
    assert driver.stopped
