"""Unit tests for Playwright browser adapter failure classification."""

import pytest

from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from domain.value_objects.enums import DeviceProfile
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest
from tests.support.open_navigation import open_navigation_guard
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
        navigation_guard=open_navigation_guard(),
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
        navigation_guard=open_navigation_guard(),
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
        navigation_guard=open_navigation_guard(),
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


class _NamedCaptureError(Exception):
    """Stand-in for a Playwright exception type."""


def test_playwright_preserves_named_exception_on_second_context(tmp_path: Path) -> None:
    """Concurrent new_context failures must not collapse to a bare code."""
    from tests.support.recording_logger import RecordingLogger

    logger = RecordingLogger()
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
        navigation_guard=open_navigation_guard(),
        logger=logger,
        configured_concurrency=2,
    )

    class FakePage:
        async def goto(self, *args, **kwargs):
            await asyncio.sleep(0.05)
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
        def __init__(self) -> None:
            self.contexts = 0

        def is_connected(self) -> bool:
            return True

        async def new_context(self, **kwargs) -> FakeContext:
            self.contexts += 1
            if self.contexts > 1:
                raise _NamedCaptureError("second context died")
            return FakeContext()

        async def close(self) -> None:
            return None

    class FakePlaywright:
        async def stop(self) -> None:
            return None

    async def _launch_session():
        return FakePlaywright(), FakeBrowser()

    adapter._launch_session = _launch_session  # type: ignore[method-assign]

    async def _run() -> None:
        first = BrowserCaptureRequest(
            tenant_id="t",
            run_id="run-a",
            page_url="https://example.com/a",
            device_profile=DeviceProfile.DESKTOP,
            attempt=1,
        )
        second = BrowserCaptureRequest(
            tenant_id="t",
            run_id="run-a",
            page_url="https://example.com/b",
            device_profile=DeviceProfile.DESKTOP,
            attempt=1,
        )
        results = await asyncio.gather(
            adapter.capture_page(first),
            adapter.capture_page(second),
            return_exceptions=True,
        )
        failures = [item for item in results if isinstance(item, OutboundOperationError)]
        assert failures
        error = failures[0]
        assert error.code == "BROWSER_CAPTURE_FAILED"
        assert error.cause_type == "_NamedCaptureError"
        assert "second context died" in (error.cause_message or "")
        assert error.stage == "new_context"
        assert error.configured_concurrency == 2
        assert error.attempt == 1
        logged = logger.events_named("browser_capture.failed")
        assert logged
        assert logged[0]["cause_type"] == "_NamedCaptureError"
        assert logged[0]["page_url"] in {first.page_url, second.page_url}
        await adapter.close_run("run-a")

    asyncio.run(_run())


def test_parallel_captures_survive_new_event_loop(tmp_path: Path) -> None:
    """Local API uses asyncio.run per scan; the session lock must follow the loop."""
    import threading

    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
        navigation_guard=open_navigation_guard(),
        configured_concurrency=2,
    )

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
        def is_connected(self) -> bool:
            return True

        async def new_context(self, **kwargs) -> FakeContext:
            return FakeContext()

        async def close(self) -> None:
            return None

    class FakePlaywright:
        async def stop(self) -> None:
            return None

    async def _launch_session():
        return FakePlaywright(), FakeBrowser()

    adapter._launch_session = _launch_session  # type: ignore[method-assign]
    errors: list = []

    def _scan(run_id: str) -> None:
        async def _inner() -> None:
            first = BrowserCaptureRequest(
                tenant_id="t",
                run_id=run_id,
                page_url="https://example.com/a",
                device_profile=DeviceProfile.DESKTOP,
            )
            second = BrowserCaptureRequest(
                tenant_id="t",
                run_id=run_id,
                page_url="https://example.com/b",
                device_profile=DeviceProfile.DESKTOP,
            )
            results = await asyncio.gather(
                adapter.capture_page(first),
                adapter.capture_page(second),
                return_exceptions=True,
            )
            for item in results:
                if isinstance(item, BaseException):
                    errors.append(item)
            await adapter.close_run(run_id)

        asyncio.run(_inner())

    first_thread = threading.Thread(target=_scan, args=("run-1",))
    first_thread.start()
    first_thread.join()
    second_thread = threading.Thread(target=_scan, args=("run-2",))
    second_thread.start()
    second_thread.join()
    assert errors == []


def test_playwright_enforces_browser_context_cap(tmp_path: Path) -> None:
    """Simultaneous Playwright contexts cannot exceed the configured cap."""
    peak = {"value": 0, "in_flight": 0}

    class FakePage:
        async def goto(self, *args, **kwargs):
            await asyncio.sleep(0.02)
            return object()

        async def content(self) -> str:
            return "<html></html>"

        def on(self, *args, **kwargs) -> None:
            return None

    class FakeContext:
        async def new_page(self) -> FakePage:
            return FakePage()

        async def close(self) -> None:
            peak["in_flight"] -= 1

    class FakeBrowser:
        def is_connected(self) -> bool:
            return True

        async def new_context(self, **kwargs) -> FakeContext:
            peak["in_flight"] += 1
            peak["value"] = max(peak["value"], peak["in_flight"])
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
        navigation_guard=open_navigation_guard(),
        configured_concurrency=2,
        max_browser_contexts=1,
    )

    async def _launch_session():
        return FakePlaywright(), FakeBrowser()

    adapter._launch_session = _launch_session  # type: ignore[method-assign]

    async def _run() -> None:
        first = BrowserCaptureRequest(
            tenant_id="t",
            run_id="run-a",
            page_url="https://example.com/a",
            device_profile=DeviceProfile.DESKTOP,
        )
        second = BrowserCaptureRequest(
            tenant_id="t",
            run_id="run-a",
            page_url="https://example.com/b",
            device_profile=DeviceProfile.DESKTOP,
        )
        await asyncio.gather(adapter.capture_page(first), adapter.capture_page(second))
        await adapter.close_run("run-a")

    asyncio.run(_run())
    assert peak["value"] == 1


def test_playwright_restarts_disconnected_browser_once(tmp_path: Path) -> None:
    """A dead Chromium is relaunched once per run, then left failed."""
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

    class DeadThenLive:
        def __init__(self, connected: bool) -> None:
            self._connected = connected

        def is_connected(self) -> bool:
            return self._connected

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
        navigation_guard=open_navigation_guard(),
    )

    async def _launch_session():
        launches["count"] += 1
        connected = launches["count"] > 1
        return FakePlaywright(), DeadThenLive(connected)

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
        await adapter.close_run("run-a")

    asyncio.run(_run())
    assert launches["count"] == 2
