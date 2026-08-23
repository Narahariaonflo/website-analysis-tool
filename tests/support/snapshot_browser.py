"""Deterministic HTTP snapshot browser for fixture-site tests."""

from __future__ import annotations

import re
from typing import Mapping, Tuple
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import BrowserCaptureRequest, BrowserEvidenceResult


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
        return BrowserEvidenceResult(
            page_url=request.page_url,
            dom_summary=html,
            console_events=console_events,
            discovered_links=self._links(request.page_url, html),
            screenshot_ref=(
                f"memory://screenshot/{request.run_id}"
                if request.capture_screenshot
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

    @staticmethod
    def _links(page_url: str, html: str) -> Tuple[str, ...]:
        """Extract absolute HTTP(S) hrefs in document order."""
        discovered: list[str] = []
        seen: set[str] = set()
        for match in _HREF_PATTERN.finditer(html):
            absolute = urljoin(page_url, match.group(1).strip())
            if not absolute.lower().startswith(("http://", "https://")):
                continue
            if absolute in seen:
                continue
            seen.add(absolute)
            discovered.append(absolute)
        return tuple(discovered)
