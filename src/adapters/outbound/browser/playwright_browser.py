"""Playwright-backed browser evidence adapter."""

from __future__ import annotations

import json
import re
import time
import traceback
from typing import Any, List, Optional, Sequence, Tuple
from uuid import uuid4

from adapters.outbound.browser.accessibility_pass import audit_page
from adapters.outbound.browser.layout_metrics import (
    companion_profile,
    layout_evaluate_script,
    viewport_for_profile,
)
from adapters.outbound.browser.navigation_guard import NavigationGuard
from adapters.outbound.browser.playwright_session import (
    RunSlot,
    RunSlotRegistry,
    browser_connected,
    context_state,
    stop_driver,
    stop_session,
)
from domain.services.link_resolution import MALFORMED_LINKS_SKIPPED, resolve_links
from domain.value_objects.enums import DeviceProfile
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.axe import AxePort
from ports.outbound.browser import BrowserPort
from ports.outbound.errors import OutboundOperationError
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.results import BrowserCaptureRequest, BrowserEvidenceResult


_HREF_PATTERN = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


class _NullLogger:
    """No-op logger when tests omit StructuredLoggerPort."""

    def debug(self, event: str, context=None) -> None:
        return None

    info = warning = error = debug


class PlaywrightBrowserAdapter(BrowserPort):
    """Capture DOM, console, network, links, and optional screenshots."""

    def __init__(
        self,
        artifact_store: ArtifactStorePort,
        navigation_timeout_ms: int,
        max_dom_chars: int,
        navigation_guard: NavigationGuard,
        launch_args: Sequence[str] = (),
        logger: Optional[StructuredLoggerPort] = None,
        configured_concurrency: int = 2,
        max_browser_contexts: int = 2,
        accessibility: Optional[AxePort] = None,
    ) -> None:
        """Store artifact persistence, capture bounds, and Chromium launch args."""
        self._artifact_store = artifact_store
        self._navigation_timeout_ms = navigation_timeout_ms
        self._max_dom_chars = max_dom_chars
        self._navigation_guard = navigation_guard
        self._launch_args: Tuple[str, ...] = tuple(launch_args)
        self._logger: StructuredLoggerPort = logger or _NullLogger()
        self._configured_concurrency = max(1, int(configured_concurrency))
        self._max_browser_contexts = max(1, int(max_browser_contexts))
        self._slots = RunSlotRegistry(self._max_browser_contexts, self._logger)
        self._accessibility = accessibility

    async def capture_page(
        self,
        request: BrowserCaptureRequest,
    ) -> BrowserEvidenceResult:
        """Navigate once and return bounded immutable page evidence."""
        started = time.perf_counter()
        slot = self._slots.acquire(request.run_id)
        await slot.context_limiter.acquire()
        slot.active_captures += 1
        stage = "policy"
        context = None
        page = None
        browser = None
        console_events: List[str] = []
        network_events: List[str] = []
        try:
            await self._navigation_guard.assert_allowed(request.page_url)
            stage = "session"
            _playwright, browser = await self._session(slot)
            stage = "new_context"
            viewport = viewport_for_profile(request.device_profile)
            context = await browser.new_context(
                viewport=viewport,
                is_mobile=request.device_profile.value == "mobile",
            )
            stage = "new_page"
            page = await context.new_page()
            page.on(
                "console",
                lambda message: console_events.append(
                    f"{message.type}: {message.text}",
                ),
            )
            page.on(
                "requestfailed",
                lambda failed: network_events.append(
                    f"failed:{failed.url}:{failed.failure}",
                ),
            )
            stage = "goto"
            response = await self._navigation_guard.navigate(
                page,
                request.page_url,
                self._navigation_timeout_ms,
            )
            if response is None:
                raise self._wrap(
                    OutboundOperationError("NAVIGATION_FAILED", True),
                    request,
                    stage,
                    started,
                    None,
                    browser,
                    context,
                )
            stage = "content"
            html = await page.content()
            truncated = len(html) > self._max_dom_chars
            dom_summary = html[: self._max_dom_chars]
            layout_metrics_json: Optional[str] = None
            companion_layout_metrics_json: Optional[str] = None
            companion_screenshot_ref: Optional[str] = None
            if request.collect_layout_metrics:
                stage = "layout_metrics"
                primary_payload = await page.evaluate(layout_evaluate_script())
                layout_metrics_json = _layout_metrics_json(
                    request.device_profile,
                    primary_payload,
                )
                stage = "layout_companion"
                other = companion_profile(request.device_profile)
                await page.set_viewport_size(viewport_for_profile(other))
                companion_payload = await page.evaluate(layout_evaluate_script())
                companion_layout_metrics_json = _layout_metrics_json(
                    other,
                    companion_payload,
                )
            screenshot_ref: Optional[str] = None
            if request.capture_screenshot:
                if request.collect_layout_metrics:
                    await page.set_viewport_size(
                        viewport_for_profile(request.device_profile),
                    )
                stage = "screenshot"
                image = await page.screenshot(full_page=False)
                stage = "persist"
                screenshot_ref = self._artifact_store.save_bytes(
                    (
                        f"{request.tenant_id}/{request.run_id}/"
                        f"{uuid4()}.png"
                    ),
                    image,
                )
                if (
                    request.collect_layout_metrics
                    and request.capture_companion_screenshot
                ):
                    other = companion_profile(request.device_profile)
                    await page.set_viewport_size(viewport_for_profile(other))
                    stage = "screenshot_companion"
                    companion_image = await page.screenshot(full_page=False)
                    companion_screenshot_ref = self._artifact_store.save_bytes(
                        (
                            f"{request.tenant_id}/{request.run_id}/"
                            f"{uuid4()}.png"
                        ),
                        companion_image,
                    )
            links = resolve_links(request.page_url, _HREF_PATTERN.findall(html))
            if links.malformed:
                self._logger.warning(
                    "browser_capture.malformed_links",
                    {
                        "scan_run_id": request.run_id,
                        "page_url": request.page_url,
                        "count": len(links.malformed),
                    },
                )
            # Snapshot first so nothing the scan triggers is reported as the page's.
            console_snapshot = tuple(console_events)
            network_snapshot = tuple(network_events)
            audit = None
            if request.run_accessibility and self._accessibility is not None:
                if request.collect_layout_metrics or companion_screenshot_ref:
                    await page.set_viewport_size(
                        viewport_for_profile(request.device_profile),
                    )
                stage = "accessibility"
                audit = await audit_page(self._accessibility, page, request, self._logger)
            return BrowserEvidenceResult(
                page_url=request.page_url,
                dom_summary=dom_summary,
                console_events=console_snapshot,
                network_events=network_snapshot,
                accessibility=audit,
                discovered_links=links.links,
                screenshot_ref=screenshot_ref,
                truncated=truncated,
                limitations=(MALFORMED_LINKS_SKIPPED,) if links.malformed else (),
                malformed_links=links.malformed,
                layout_metrics_json=layout_metrics_json,
                companion_layout_metrics_json=companion_layout_metrics_json,
                companion_screenshot_ref=companion_screenshot_ref,
            )
        except OutboundOperationError as exc:
            if exc.stage is None:
                wrapped = self._wrap(exc, request, stage, started, None, browser, context)
                self._log_failure(request, wrapped)
                raise wrapped from exc
            self._log_failure(request, exc)
            raise
        except Exception as exc:
            wrapped = self._wrap(
                OutboundOperationError("BROWSER_CAPTURE_FAILED", True),
                request,
                stage,
                started,
                exc,
                browser,
                context,
            )
            self._log_failure(request, wrapped)
            raise wrapped from exc
        finally:
            slot.active_captures = max(0, slot.active_captures - 1)
            if context is not None:
                try:
                    await context.close()
                except Exception as close_exc:
                    self._logger.error(
                        "browser_capture.context_close_failed",
                        {
                            "scan_run_id": request.run_id,
                            "page_url": request.page_url,
                            "cause_type": type(close_exc).__name__,
                            "cause_message": str(close_exc),
                            "traceback": traceback.format_exc(),
                            "stage": "context_close",
                        },
                    )
            slot.context_limiter.release()

    async def close_run(self, run_id: str) -> None:
        """Close only the Chromium owned by this worker's loop; other workers are untouched."""
        slot = self._slots.release(run_id)
        if slot is None:
            return
        async with slot.lock:
            session, slot.session = slot.session, None
        if session is not None:
            await stop_session(session, self._logger)

    async def _session(self, slot: RunSlot) -> Tuple[Any, Any]:
        """Return this run's Chromium, launching or restarting it at most once."""
        async with slot.lock:
            existing = slot.session
            if existing is not None and browser_connected(existing[1]) is not False:
                return existing
            if existing is not None:
                await stop_session(existing, self._logger)
                slot.session = None
                if slot.restarts >= 1:
                    raise OutboundOperationError(
                        "BROWSER_DISCONNECTED",
                        True,
                        stage="session",
                    )
                slot.restarts = 1
            slot.session = await self._launch_session()
            return slot.session

    def _wrap(
        self,
        error: OutboundOperationError,
        request: BrowserCaptureRequest,
        stage: str,
        started: float,
        cause: Optional[BaseException],
        browser: Any,
        context: Any,
    ) -> OutboundOperationError:
        """Attach capture diagnostics without dropping the provider exception."""
        cause_type = type(cause).__name__ if cause is not None else error.cause_type
        cause_message = str(cause) if cause is not None else error.cause_message
        return OutboundOperationError(
            error.code,
            error.retryable,
            cause_type=cause_type,
            cause_message=cause_message,
            stage=stage,
            attempt=request.attempt,
            traceback_text=traceback.format_exc() if cause is not None else error.traceback_text,
            browser_connected=browser_connected(browser),
            context_state=context_state(context),
            elapsed_ms=(time.perf_counter() - started) * 1000,
            active_captures=self._slots.active_captures(request.run_id),
            configured_concurrency=self._configured_concurrency,
        )

    def _log_failure(
        self,
        request: BrowserCaptureRequest,
        error: OutboundOperationError,
    ) -> None:
        """Emit the full capture failure, not only the machine code."""
        payload = {
            "tenant_id": request.tenant_id,
            "scan_run_id": request.run_id,
            "page_url": request.page_url,
            **dict(error.to_log_context()),
        }
        self._logger.error("browser_capture.failed", payload)

    async def _launch_session(self) -> Tuple[Any, Any]:
        """Start Playwright and launch Chromium."""
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise OutboundOperationError(
                "PLAYWRIGHT_UNAVAILABLE",
                False,
                cause_type=type(exc).__name__,
                cause_message=str(exc),
                stage="session",
            ) from exc
        playwright = await async_playwright().start()
        try:
            browser = await playwright.chromium.launch(
                headless=True,
                args=[*self._launch_args, *self._navigation_guard.launch_args()],
                proxy=self._navigation_guard.proxy_settings(),
            )
        except BaseException:
            await stop_driver(playwright, self._logger)
            raise
        return playwright, browser


def _layout_metrics_json(
    profile: DeviceProfile,
    payload: dict[str, object],
) -> str:
    """Serialize evaluate output for application-layer parsing."""
    small = int(payload.get("smallTextCount", 0))  # type: ignore[arg-type]
    clipped = int(payload.get("clippedTextCount", 0))  # type: ignore[arg-type]
    overflow_px = int(payload.get("horizontalOverflowPx", 0))  # type: ignore[arg-type]
    ratio = float(payload.get("largeEmptyRegionRatio", 0.0))  # type: ignore[arg-type]
    summary = (
        f"profile={profile.value}; "
        f"viewport={payload.get('viewportWidth')}x{payload.get('viewportHeight')}; "
        f"horizontal_overflow_px={overflow_px}; "
        f"small_text_nodes={small}; "
        f"clipped_text_nodes={clipped}; "
        f"large_empty_region_ratio={ratio:.2f}"
    )
    return json.dumps(
        {
            "device_profile": profile.value,
            "viewport_width": int(payload.get("viewportWidth", 0)),  # type: ignore[arg-type]
            "viewport_height": int(payload.get("viewportHeight", 0)),  # type: ignore[arg-type]
            "horizontal_overflow_px": overflow_px,
            "small_text_count": small,
            "clipped_text_count": clipped,
            "large_empty_region_ratio": ratio,
            "evidence_summary": summary,
        },
        separators=(",", ":"),
    )
