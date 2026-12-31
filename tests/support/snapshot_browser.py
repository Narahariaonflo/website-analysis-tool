"""Deterministic HTTP snapshot browser for fixture-site tests."""

from __future__ import annotations

import json
import re
from typing import Mapping, Tuple
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from domain.services.link_resolution import MALFORMED_LINKS_SKIPPED, resolve_links
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import (
    AccessibilityAuditResult,
    BrowserCaptureRequest,
    BrowserEvidenceResult,
)


_HREF_PATTERN = re.compile(
    r"""href\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)


class SnapshotBrowserAdapter:
    """Fetch fixture HTML without Playwright for deterministic acceptance."""

    def __init__(
        self,
        console_events_by_path: Mapping[str, Tuple[str, ...]] | None = None,
        fail: bool = False,
    ) -> None:
        """Store optional console fixtures and failure injection."""
        self._console_events_by_path = dict(console_events_by_path or {})
        self.fail = fail
        self.calls = 0

    async def capture_page(
        self,
        request: BrowserCaptureRequest,
    ) -> BrowserEvidenceResult:
        """Return HTML, discovered links, and optional screenshot reference."""
        self.calls += 1
        if self.fail:
            raise OutboundOperationError("NAVIGATION_FAILED", False)
        html = self._fetch(request.page_url)
        path = urlsplit(request.page_url).path
        console_events: Tuple[str, ...] = ()
        for token, events in self._console_events_by_path.items():
            if token in path:
                console_events = events
                break
        links = resolve_links(request.page_url, _HREF_PATTERN.findall(html))
        layout_primary = None
        layout_companion = None
        if request.collect_layout_metrics:
            layout_primary, layout_companion = _fixture_layout_json(
                path,
                request.device_profile.value,
            )
        return BrowserEvidenceResult(
            page_url=request.page_url,
            dom_summary=html,
            console_events=console_events,
            discovered_links=links.links,
            malformed_links=links.malformed,
            limitations=(MALFORMED_LINKS_SKIPPED,) if links.malformed else (),
            screenshot_ref=(
                f"memory://screenshot/{request.run_id}"
                if request.capture_screenshot
                else None
            ),
            companion_screenshot_ref=(
                f"memory://screenshot/{request.run_id}/companion"
                if request.capture_screenshot
                and request.capture_companion_screenshot
                else None
            ),
            layout_metrics_json=layout_primary,
            companion_layout_metrics_json=layout_companion,
            # No DOM to audit here; real axe runs in test_accessibility_axe.py.
            accessibility=(
                AccessibilityAuditResult(page_url=request.page_url)
                if request.run_accessibility
                else None
            ),
        )

    async def close_run(self, run_id: str) -> None:
        """Snapshot browsers do not hold a process-wide Chromium session."""
        del run_id

    @staticmethod
    def _fetch(url: str) -> str:
        """Download fixture HTML or raise a permanent capture failure."""
        request = Request(url, headers={"User-Agent": "orca-fixture-browser/1.0"})
        try:
            with urlopen(request, timeout=5) as response:
                return response.read().decode("utf-8", errors="replace")
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            raise OutboundOperationError("NAVIGATION_FAILED", False) from exc


def _layout_json(
    profile: str,
    *,
    overflow: int,
    small: int = 0,
    clipped: int = 0,
    empty_ratio: float = 0.0,
) -> str:
    width = 390 if profile == "mobile" else 1280
    height = 844 if profile == "mobile" else 720
    summary = (
        f"profile={profile}; viewport={width}x{height}; "
        f"horizontal_overflow_px={overflow}; small_text_nodes={small}"
    )
    return json.dumps(
        {
            "device_profile": profile,
            "viewport_width": width,
            "viewport_height": height,
            "horizontal_overflow_px": overflow,
            "small_text_count": small,
            "clipped_text_count": clipped,
            "large_empty_region_ratio": empty_ratio,
            "evidence_summary": summary,
        },
        separators=(",", ":"),
    )


def _fixture_layout_json(
    path: str,
    primary_profile: str,
) -> tuple[str, str]:
    """Return primary and companion layout JSON for fixture paths."""
    companion = "desktop" if primary_profile == "mobile" else "mobile"
    if "layout_mobile_overflow" in path:
        primary_overflow = 810 if primary_profile == "mobile" else 0
        companion_overflow = 0 if companion == "desktop" else 810
        return (
            _layout_json(primary_profile, overflow=primary_overflow, small=4),
            _layout_json(companion, overflow=companion_overflow, small=0),
        )
    if "layout_mobile_ok" in path:
        return (
            _layout_json(primary_profile, overflow=0),
            _layout_json(companion, overflow=0),
        )
    return (
        _layout_json(primary_profile, overflow=0),
        _layout_json(companion, overflow=0),
    )
