"""Deterministic HTTP snapshot browser for fixture-site tests."""

from __future__ import annotations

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
