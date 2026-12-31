"""Deterministic HTML link discovery without browser ownership."""

from __future__ import annotations

import re
from typing import Callable, Optional, Tuple
from urllib.parse import urljoin

from ports.outbound.link_discovery import LinkDiscoveryPort
from ports.outbound.results import DiscoveredLink
from ports.outbound.time_budget import TimeBudget


_HREF_PATTERN = re.compile(
    r"""href\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)


class HtmlLinkDiscovery(LinkDiscoveryPort):
    """Extract absolute href candidates from fetched HTML."""

    def __init__(
        self,
        fetch_html: Callable[[str, Optional[TimeBudget]], str],
    ) -> None:
        """Inject a policy-aware HTML fetcher callback."""
        self._fetch_html = fetch_html

    def discover(
        self,
        page_url: str,
        caller_budget: Optional[TimeBudget] = None,
    ) -> Tuple[DiscoveredLink, ...]:
        """Return unique absolute HTTP(S) links in document order."""
        html = self._fetch_html(page_url, caller_budget)
        discovered: list[DiscoveredLink] = []
        seen: set[str] = set()
        for match in _HREF_PATTERN.finditer(html):
            href = match.group(1).strip()
            try:
                absolute = urljoin(page_url, href)
            except ValueError:
                # Unparseable: pass it on so the planner logs and drops it.
                absolute = href
            if not absolute.lower().startswith(("http://", "https://")):
                continue
            if absolute in seen:
                continue
            seen.add(absolute)
            discovered.append(DiscoveredLink(url=absolute))
        return tuple(discovered)
