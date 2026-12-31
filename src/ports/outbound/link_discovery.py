"""Outbound link-discovery contract used by crawl planning."""

from __future__ import annotations

from typing import Optional, Protocol, Tuple

from ports.outbound.results import DiscoveredLink
from ports.outbound.time_budget import TimeBudget


class LinkDiscoveryPort(Protocol):
    """Discover candidate same-page links without browser ownership."""

    def discover(
        self,
        page_url: str,
        caller_budget: Optional[TimeBudget] = None,
    ) -> Tuple[DiscoveredLink, ...]:
        """Return discovered links for one approved page URL.

        The fetch never outlasts ``caller_budget``.
        """
