"""Reproduce Playwright one-browser two-context capture behavior."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from bootstrap.container import _browser_launch_args
from domain.value_objects.enums import DeviceProfile
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest
from tests.support.recording_logger import RecordingLogger
from tests.support.open_navigation import loopback_navigation_guard

pytest.importorskip("playwright")

HTML_A = b"<html><body><h1>page-a</h1></body></html>"
HTML_B = b"<html><body><h1>page-b</h1></body></html>"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = HTML_B if self.path.startswith("/b") else HTML_A
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        del format, args


@pytest.fixture(scope="module")
def local_site() -> Tuple[str, str]:
    """Serve two HTML paths on a background thread."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    base = f"http://{host}:{port}"
    try:
        yield f"{base}/a", f"{base}/b"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def _record(
    name: str,
    ok: bool,
    duration_ms: float,
    connected: Optional[bool],
    error: Optional[BaseException] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "case": name,
        "ok": ok,
        "duration_ms": duration_ms,
        "browser_connected": connected,
        "exception_type": type(error).__name__ if error else None,
        "exception_message": str(error) if error else None,
    }
    if isinstance(error, OutboundOperationError):
        payload.update(dict(error.to_log_context()))
    return payload


async def _raw_playwright_cases(url_a: str, url_b: str) -> List[Dict[str, Any]]:
    """Drive Chromium without the adapter to isolate Playwright itself."""
    from playwright.async_api import async_playwright

    records: List[Dict[str, Any]] = []
    driver = await async_playwright().start()
    browser = await driver.chromium.launch(
        headless=True,
        args=list(_browser_launch_args()),
    )

    async def _one(url: str) -> None:
        context = await browser.new_context(viewport={"width": 1280, "height": 720})
        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        html = await page.content()
        assert "page-" in html
        await context.close()

    started = time.perf_counter()
    try:
        await _one(url_a)
        records.append(_record("A_one_context", True, (time.perf_counter() - started) * 1000, browser.is_connected()))
    except Exception as exc:
        records.append(_record("A_one_context", False, (time.perf_counter() - started) * 1000, browser.is_connected(), exc))

    started = time.perf_counter()
    try:
        await asyncio.gather(_one(url_a), _one(url_a))
        records.append(_record("B_two_same_url_concurrent", True, (time.perf_counter() - started) * 1000, browser.is_connected()))
    except Exception as exc:
        records.append(_record("B_two_same_url_concurrent", False, (time.perf_counter() - started) * 1000, browser.is_connected(), exc))

    started = time.perf_counter()
    try:
        await _one(url_a)
        await _one(url_b)
        records.append(_record("C_two_sequential", True, (time.perf_counter() - started) * 1000, browser.is_connected()))
    except Exception as exc:
        records.append(_record("C_two_sequential", False, (time.perf_counter() - started) * 1000, browser.is_connected(), exc))

    started = time.perf_counter()
    try:
        await asyncio.gather(_one(url_a), _one(url_b))
        records.append(_record("D_two_urls_concurrent", True, (time.perf_counter() - started) * 1000, browser.is_connected()))
    except Exception as exc:
        records.append(_record("D_two_urls_concurrent", False, (time.perf_counter() - started) * 1000, browser.is_connected(), exc))

    await browser.close()
    await driver.stop()
    return records


async def _adapter_same_url_concurrent(tmp_path: Path, url_a: str) -> Dict[str, Any]:
    """Case E: two adapter capture_page calls on one run_id."""
    logger = RecordingLogger()
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=30000,
        max_dom_chars=200000,
        navigation_guard=loopback_navigation_guard(),
        launch_args=_browser_launch_args(),
        logger=logger,
        configured_concurrency=2,
    )
    request_a = BrowserCaptureRequest(
        tenant_id="t",
        run_id="parallel-e",
        page_url=url_a,
        device_profile=DeviceProfile.DESKTOP,
        attempt=1,
    )
    request_b = BrowserCaptureRequest(
        tenant_id="t",
        run_id="parallel-e",
        page_url=url_a,
        device_profile=DeviceProfile.DESKTOP,
        attempt=1,
    )
    started = time.perf_counter()
    try:
        results = await asyncio.gather(
            adapter.capture_page(request_a),
            adapter.capture_page(request_b),
            return_exceptions=True,
        )
        failures = [item for item in results if isinstance(item, BaseException)]
        ok = not failures
        error = failures[0] if failures else None
        connected = None
        slot = adapter._slots.get("parallel-e")
        if slot is not None and slot.session is not None:
            connected = _browser_connected(slot.session[1])
        record = _record("E_adapter_same_url_concurrent", ok, (time.perf_counter() - started) * 1000, connected, error)
        record["failures"] = len(failures)
        record["logs"] = logger.events_named("browser_capture.failed")
        return record
    finally:
        await adapter.close_run("parallel-e")


def _browser_connected(browser: Any) -> Optional[bool]:
    getter = getattr(browser, "is_connected", None)
    if getter is None:
        return None
    return bool(getter())


@pytest.mark.browser
def test_playwright_parallel_contexts_on_local_fixture(tmp_path: Path, local_site: Tuple[str, str]) -> None:
    """Record A–E outcomes for one Chromium and two contexts."""
    url_a, url_b = local_site
    records = asyncio.run(_raw_playwright_cases(url_a, url_b))
    records.append(asyncio.run(_adapter_same_url_concurrent(tmp_path, url_a)))
    failures = [item for item in records if not item["ok"]]
    assert not failures, records


@pytest.mark.browser
@pytest.mark.network
@pytest.mark.skipif(
    os.environ.get("ORCA_LIVE_NETWORK") != "1",
    reason="Set ORCA_LIVE_NETWORK=1 for live TravisMathew parallel capture",
)
def test_playwright_two_contexts_on_travismathew(tmp_path: Path) -> None:
    """Two concurrent adapter captures against TravisMathew must both return DOM."""
    logger = RecordingLogger()
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=30000,
        max_dom_chars=200000,
        navigation_guard=loopback_navigation_guard(),
        launch_args=_browser_launch_args(),
        logger=logger,
        configured_concurrency=2,
    )
    home = "https://travismathew.com/"
    stores = "https://travismathew.com/pages/stores"

    async def _run() -> Tuple[Any, Any]:
        first = BrowserCaptureRequest(
            tenant_id="t",
            run_id="tm-parallel",
            page_url=home,
            device_profile=DeviceProfile.DESKTOP,
            capture_screenshot=True,
        )
        second = BrowserCaptureRequest(
            tenant_id="t",
            run_id="tm-parallel",
            page_url=stores,
            device_profile=DeviceProfile.DESKTOP,
            capture_screenshot=True,
        )
        try:
            return await asyncio.gather(
                adapter.capture_page(first),
                adapter.capture_page(second),
                return_exceptions=True,
            )
        finally:
            await adapter.close_run("tm-parallel")

    left, right = asyncio.run(_run())
    failures = [item for item in (left, right) if isinstance(item, BaseException)]
    assert not failures, {
        "left": left if isinstance(left, BaseException) else "ok",
        "right": right if isinstance(right, BaseException) else "ok",
        "logs": logger.events_named("browser_capture.failed"),
    }
    assert "<html" in left.dom_summary.lower()
    assert "<html" in right.dom_summary.lower()


_TM_BATCH1 = (
    "https://travismathew.com/",
    "https://travismathew.com/pages/stores",
    "https://travismathew.com/collections/new-mens-polos",
    "https://travismathew.com/collections/mens-new-pants",
    "https://travismathew.com/collections/new-mens-tees",
    "https://travismathew.com/collections/new-mens-outerwear",
    "https://travismathew.com/collections/new-mens-shoes",
    "https://travismathew.com/collections/new-mens-hats",
    "https://travismathew.com/collections/mens-new-arrivals",
    "https://travismathew.com/collections/mens-golf-shoes",
    "https://travismathew.com/collections/golf-polos",
    "https://travismathew.com/collections/golf-pants",
    "https://travismathew.com/collections/golf-outerwear",
    "https://travismathew.com/collections/golf-shorts",
    "https://travismathew.com/collections/golf-accessories",
    "https://travismathew.com/collections/womens-golf",
    "https://travismathew.com/collections/shop-all-golf",
    "https://travismathew.com/collections/lights-out",
    "https://travismathew.com/collections/mlb",
    "https://travismathew.com/collections/collegiate-collection",
)


@pytest.mark.browser
@pytest.mark.network
@pytest.mark.skipif(
    os.environ.get("ORCA_LIVE_NETWORK") != "1",
    reason="Set ORCA_LIVE_NETWORK=1 for live TravisMathew parallel capture",
)
def test_playwright_twenty_urls_semaphore_two_on_travismathew(tmp_path: Path) -> None:
    """Match production: 20 URLs, concurrency 2, screenshots, one Browser."""
    from application.evidence.browser_evidence_collector import BrowserEvidenceCollector
    from application.limit_services.cost_governor import InMemoryCostGovernor
    from application.orchestration.finding_aggregation import FindingAggregationService
    from application.security.sensitive_data_masker import SensitiveDataMasker
    from application.use_cases.process_inspection_batch import ProcessInspectionBatch
    from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
    from domain.entities.analysis_run import AnalysisRun, PageTarget
    from domain.value_objects.enums import RunState
    from domain.value_objects.operational import CoverageStats, RetryPolicy
    from domain.value_objects.scan import ScanPreferences, TargetUrl
    from datetime import datetime, timedelta, timezone
    from unittest.mock import Mock

    logger = RecordingLogger()
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=30000,
        max_dom_chars=200000,
        navigation_guard=loopback_navigation_guard(),
        launch_args=_browser_launch_args(),
        logger=logger,
        configured_concurrency=2,
    )
    collector = BrowserEvidenceCollector(
        browser=adapter,
        artifact_store=FilesystemArtifactStore(tmp_path),
        cost_governor=InMemoryCostGovernor(
            max_pages=100,
            max_depth=4,
            resource_limits={"screenshots": 100, "pages": 100},
            policy_version="test",
        ),
        masker=SensitiveDataMasker(()),
        logger=logger,
        retry_policy=RetryPolicy(
            max_retries=2,
            base_delay_ms=500,
            max_delay_ms=2000,
            jitter_ratio=0.2,
        ),
    )
    run = AnalysisRun(
        tenant_id="t",
        target_url=TargetUrl("https://travismathew.com/"),
        preferences=ScanPreferences(20, 1),
        state=RunState.RUNNING,
    )
    run.pages = [PageTarget(url=url, depth=0) for url in _TM_BATCH1]
    run.coverage = CoverageStats(20, 20, 20)

    class Repo:
        def get_run(self, tenant_id: str, run_id: str):
            return run

        def save_run(self, saved):
            nonlocal run
            run = saved

    worker = ProcessInspectionBatch(
        repository=Repo(),
        browser_evidence_collector=collector,
        agent_execution_coordinator=Mock(),
        finding_aggregation=FindingAggregationService(),
        logger=logger,
        metrics=InMemoryMetricsAdapter("test"),
        run_timeout_seconds=900,
        max_parallel_pages=2,
        capture_screenshots=True,
    )

    async def _run():
        try:
            return await worker.collect_evidence(
                "t",
                "tm-batch",
                run,
                run.pages,
                datetime.now(timezone.utc) + timedelta(seconds=900),
            )
        finally:
            await adapter.close_run("tm-batch")

    evidence, durations, limitations, failed = asyncio.run(_run())
    captured = [url for url, ref in evidence.items() if ref.dom_summary.strip()]
    assert failed == 0, {
        "failed": failed,
        "captured": captured,
        "limitations": limitations,
        "logs": logger.events_named("browser_capture.failed")[:5],
        "durations": durations,
    }
    assert len(captured) == 20
