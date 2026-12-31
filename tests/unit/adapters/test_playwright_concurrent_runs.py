"""Regression: concurrent workers must not orphan each other's Chromium."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from domain.value_objects.enums import DeviceProfile
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest
from tests.support.recording_logger import RecordingLogger
from tests.support.open_navigation import open_navigation_guard

_STEP_TIMEOUT_SECONDS = 10.0
_SAME_RUN = "run-shared"

Action = Callable[[], Awaitable[Any]]


class _FakePage:
    def __init__(self, browser: "_FakeBrowser") -> None:
        self._browser = browser

    async def goto(self, *args: Any, **kwargs: Any) -> object:
        if self._browser.fail_goto:
            raise RuntimeError("worker interrupted mid-capture")
        if self._browser.gate is not None:
            await self._browser.gate()
        return object()

    async def content(self) -> str:
        return "<html></html>"

    def on(self, *args: Any, **kwargs: Any) -> None:
        return None


class _FakeContext:
    def __init__(self, browser: "_FakeBrowser") -> None:
        self._browser = browser

    async def new_page(self) -> _FakePage:
        return _FakePage(self._browser)

    async def close(self) -> None:
        return None


class _FakeBrowser:
    def __init__(self, owner: str, gate: Optional[Callable[[], Awaitable[None]]] = None) -> None:
        self.owner = owner
        self.closed = False
        self.disconnected = False
        self.fail_goto = False
        self.gate = gate

    def is_connected(self) -> bool:
        return not self.closed and not self.disconnected

    async def new_context(self, **kwargs: Any) -> _FakeContext:
        return _FakeContext(self)

    async def close(self) -> None:
        self.closed = True


class _FakePlaywright:
    def __init__(self) -> None:
        self.stopped = False

    async def stop(self) -> None:
        self.stopped = True


class _Launcher:
    """Replace Chromium launch and record who launched what."""

    def __init__(self, gate: Optional[Callable[[], Awaitable[None]]] = None) -> None:
        self.sessions: List[Tuple[_FakePlaywright, _FakeBrowser]] = []
        self._guard = threading.Lock()
        self._gate = gate

    async def launch(self) -> Tuple[_FakePlaywright, _FakeBrowser]:
        session = (_FakePlaywright(), _FakeBrowser(threading.current_thread().name, self._gate))
        with self._guard:
            self.sessions.append(session)
        return session

    def browsers_of(self, owner: str) -> List[_FakeBrowser]:
        return [browser for _, browser in self.sessions if browser.owner == owner]

    def assert_all_cleaned(self) -> None:
        assert all(browser.closed for _, browser in self.sessions), "orphaned Chromium"
        assert all(driver.stopped for driver, _ in self.sessions), "orphaned Playwright driver"


def _adapter(
    tmp_path: Path,
    launcher: _Launcher,
    max_contexts: int = 2,
    logger: Optional[RecordingLogger] = None,
) -> PlaywrightBrowserAdapter:
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=1000,
        max_dom_chars=1000,
        navigation_guard=open_navigation_guard(),
        logger=logger,
        max_browser_contexts=max_contexts,
    )
    adapter._launch_session = launcher.launch  # type: ignore[method-assign]
    return adapter


def _request(run_id: str, suffix: str = "1") -> BrowserCaptureRequest:
    return BrowserCaptureRequest(
        tenant_id="t",
        run_id=run_id,
        page_url=f"https://example.com/{suffix}",
        device_profile=DeviceProfile.DESKTOP,
    )


class _Sequencer:
    """Force a deterministic cross-thread interleaving of async steps."""

    def __init__(self, order: Sequence[Tuple[str, str]]) -> None:
        self._order = list(order)
        self._index = 0
        self._cond = threading.Condition()

    async def run(self, owner: str, step: str, action: Action) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._wait_turn, owner, step)
        try:
            await action()
        finally:
            with self._cond:
                self._index += 1
                self._cond.notify_all()

    def _wait_turn(self, owner: str, step: str) -> None:
        with self._cond:
            ready = self._cond.wait_for(
                lambda: self._order[self._index] == (owner, step),
                timeout=_STEP_TIMEOUT_SECONDS,
            )
            assert ready, f"step {(owner, step)} never scheduled"


def _run_interleaved(
    order: Sequence[Tuple[str, str]],
    actions: Dict[Tuple[str, str], Action],
) -> Dict[str, BaseException]:
    """Run each owner on its own thread and event loop; return per-owner errors."""
    sequencer = _Sequencer(order)
    errors: Dict[str, BaseException] = {}

    def _worker(owner: str) -> None:
        async def _main() -> None:
            for who, step in order:
                if who == owner:
                    await sequencer.run(owner, step, actions[(who, step)])

        try:
            asyncio.run(_main())
        except BaseException as exc:  # noqa: BLE001 - returned for assertions
            errors[owner] = exc

    owners = sorted({owner for owner, _ in order})
    threads = [threading.Thread(target=_worker, args=(name,), name=name) for name in owners]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=_STEP_TIMEOUT_SECONDS * 3)
    return errors


def test_two_run_threads_each_keep_one_chromium_and_close_it(tmp_path: Path) -> None:
    """Interleaved distinct runs launch one browser each and close all."""
    launcher = _Launcher()
    adapter = _adapter(tmp_path, launcher)
    order = [("a", "c1"), ("b", "c1"), ("a", "c2"), ("b", "c2"), ("a", "close"), ("b", "close")]
    actions: Dict[Tuple[str, str], Action] = {}
    for owner in ("a", "b"):
        run_id = f"run-{owner}"
        actions[(owner, "c1")] = lambda r=run_id: adapter.capture_page(_request(r, "1"))
        actions[(owner, "c2")] = lambda r=run_id: adapter.capture_page(_request(r, "2"))
        actions[(owner, "close")] = lambda r=run_id: adapter.close_run(r)
    assert not _run_interleaved(order, actions)
    assert len(launcher.sessions) == 2, "expected one Chromium per run"
    launcher.assert_all_cleaned()


def test_two_workers_same_run_id_separate_loops_each_close_only_own_slot(tmp_path: Path) -> None:
    """Defect B: duplicate workers for one run_id must not overwrite or close each other."""
    launcher = _Launcher()
    logger = RecordingLogger()
    adapter = _adapter(tmp_path, launcher, logger=logger)
    order = [
        ("a", "c1"),
        ("b", "c1"),
        ("a", "c2"),
        ("b", "c2"),
        ("b", "close"),
        ("a", "c3"),
        ("a", "close"),
    ]
    actions: Dict[Tuple[str, str], Action] = {}
    for owner in ("a", "b"):
        actions[(owner, "c1")] = lambda: adapter.capture_page(_request(_SAME_RUN, "1"))
        actions[(owner, "c2")] = lambda: adapter.capture_page(_request(_SAME_RUN, "2"))
        actions[(owner, "close")] = lambda: adapter.close_run(_SAME_RUN)
    actions[("a", "c3")] = lambda: adapter.capture_page(_request(_SAME_RUN, "3"))
    assert not _run_interleaved(order, actions)
    assert len(launcher.sessions) == 2, "one Chromium per worker, none relaunched"
    assert launcher.browsers_of("a")[0].closed and launcher.browsers_of("b")[0].closed
    launcher.assert_all_cleaned()
    assert not logger.events_named("browser_session.close_skipped_foreign_loop")
    assert not logger.events_named("browser_session.stale_loop_slot_replaced")


def test_interrupted_worker_closes_own_browser_and_leaves_sibling_running(tmp_path: Path) -> None:
    """A worker that fails mid-capture and closes in finally must not touch its sibling."""
    launcher = _Launcher()
    adapter = _adapter(tmp_path, launcher)
    order = [
        ("a", "c1"),
        ("b", "c1"),
        ("a", "interrupted"),
        ("b", "c2"),
        ("b", "close"),
    ]

    async def _interrupted() -> None:
        launcher.browsers_of("a")[0].fail_goto = True
        try:
            await adapter.capture_page(_request(_SAME_RUN, "2"))
        finally:
            await adapter.close_run(_SAME_RUN)

    async def _sibling_alive_then_capture() -> None:
        assert not launcher.browsers_of("b")[0].closed, "sibling browser closed by interrupted worker"
        await adapter.capture_page(_request(_SAME_RUN, "2"))

    actions: Dict[Tuple[str, str], Action] = {
        ("a", "c1"): lambda: adapter.capture_page(_request(_SAME_RUN, "1")),
        ("b", "c1"): lambda: adapter.capture_page(_request(_SAME_RUN, "1")),
        ("a", "interrupted"): _interrupted,
        ("b", "c2"): _sibling_alive_then_capture,
        ("b", "close"): lambda: adapter.close_run(_SAME_RUN),
    }
    errors = _run_interleaved(order, actions)
    assert isinstance(errors.get("a"), OutboundOperationError)
    assert "b" not in errors, errors
    assert len(launcher.sessions) == 2
    launcher.assert_all_cleaned()


def test_disconnect_restarts_only_the_affected_worker_once(tmp_path: Path) -> None:
    """A disconnected browser restarts once for its own worker; the sibling is untouched."""
    launcher = _Launcher()
    adapter = _adapter(tmp_path, launcher)
    order = [("a", "c1"), ("b", "c1"), ("a", "c2"), ("b", "c2"), ("a", "close"), ("b", "close")]

    async def _after_disconnect() -> None:
        launcher.browsers_of("a")[0].disconnected = True
        await adapter.capture_page(_request(_SAME_RUN, "2"))

    actions: Dict[Tuple[str, str], Action] = {
        ("a", "c1"): lambda: adapter.capture_page(_request(_SAME_RUN, "1")),
        ("b", "c1"): lambda: adapter.capture_page(_request(_SAME_RUN, "1")),
        ("a", "c2"): _after_disconnect,
        ("b", "c2"): lambda: adapter.capture_page(_request(_SAME_RUN, "2")),
        ("a", "close"): lambda: adapter.close_run(_SAME_RUN),
        ("b", "close"): lambda: adapter.close_run(_SAME_RUN),
    }
    assert not _run_interleaved(order, actions)
    assert len(launcher.browsers_of("a")) == 2, "worker a restarts exactly once"
    assert len(launcher.browsers_of("b")) == 1, "worker b is never restarted"
    launcher.assert_all_cleaned()


def test_context_cap_applies_per_worker_not_across_workers(tmp_path: Path) -> None:
    """Each worker honours the cap independently; one slow worker never starves another."""
    in_flight: Dict[str, int] = {}
    peak: Dict[str, int] = {}
    guard = threading.Lock()

    async def _gate() -> None:
        name = threading.current_thread().name
        with guard:
            in_flight[name] = in_flight.get(name, 0) + 1
            peak[name] = max(peak.get(name, 0), in_flight[name])
        await asyncio.sleep(0.1)
        with guard:
            in_flight[name] -= 1

    launcher = _Launcher(_gate)
    adapter = _adapter(tmp_path, launcher, max_contexts=1)
    errors: List[BaseException] = []

    def _worker() -> None:
        async def _main() -> None:
            try:
                await asyncio.gather(
                    adapter.capture_page(_request(_SAME_RUN, "1")),
                    adapter.capture_page(_request(_SAME_RUN, "2")),
                )
            finally:
                await adapter.close_run(_SAME_RUN)

        try:
            asyncio.run(_main())
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_worker, name=f"w{n}") for n in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=_STEP_TIMEOUT_SECONDS * 3)
    assert not errors, errors
    assert peak == {"w1": 1, "w2": 1}, peak
    launcher.assert_all_cleaned()


def _wait_closed(loop: asyncio.AbstractEventLoop) -> None:
    """Block a helper thread until another worker's event loop has closed."""
    deadline = time.monotonic() + _STEP_TIMEOUT_SECONDS
    while not loop.is_closed():
        assert time.monotonic() < deadline, "worker loop never closed"
        time.sleep(0.01)


def test_abandoned_loop_slot_is_warned_and_pruned(tmp_path: Path) -> None:
    """A worker that dies without close_run leaves a warned, pruned slot (no silent reuse)."""
    launcher = _Launcher()
    logger = RecordingLogger()
    adapter = _adapter(tmp_path, launcher, logger=logger)
    order = [("a", "c1"), ("b", "c1"), ("b", "close")]
    loops: Dict[str, asyncio.AbstractEventLoop] = {}

    async def _a_capture_then_die() -> None:
        loops["a"] = asyncio.get_running_loop()
        await adapter.capture_page(_request(_SAME_RUN, "1"))

    async def _b_capture_after_a_loop_closed() -> None:
        await asyncio.get_running_loop().run_in_executor(None, _wait_closed, loops["a"])
        await adapter.capture_page(_request(_SAME_RUN, "1"))

    actions: Dict[Tuple[str, str], Action] = {
        ("a", "c1"): _a_capture_then_die,
        ("b", "c1"): _b_capture_after_a_loop_closed,
        ("b", "close"): lambda: adapter.close_run(_SAME_RUN),
    }
    assert not _run_interleaved(order, actions)
    warnings = logger.events_named("browser_session.abandoned_loop_slot")
    assert len(warnings) == 1, logger.records
    assert warnings[0]["scan_run_id"] == _SAME_RUN
    assert warnings[0]["had_session"] is True
    assert len(launcher.sessions) == 2
    assert launcher.browsers_of("b")[0].closed
    assert not launcher.browsers_of("a")[0].closed, "cross-loop teardown is impossible; must be reported, not hidden"


def test_close_run_without_slot_is_a_noop(tmp_path: Path) -> None:
    """Closing an unknown run must not raise or launch anything."""
    launcher = _Launcher()
    adapter = _adapter(tmp_path, launcher)
    asyncio.run(adapter.close_run("never-seen"))
    assert launcher.sessions == []


def test_same_loop_reuses_one_browser_per_run(tmp_path: Path) -> None:
    """Within one worker the browser is reused across batches and closed once."""
    launcher = _Launcher()
    adapter = _adapter(tmp_path, launcher)

    async def _main() -> None:
        await adapter.capture_page(_request(_SAME_RUN, "1"))
        await adapter.capture_page(_request(_SAME_RUN, "2"))
        await adapter.close_run(_SAME_RUN)

    asyncio.run(_main())
    assert len(launcher.sessions) == 1
    launcher.assert_all_cleaned()
