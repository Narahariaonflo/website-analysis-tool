"""S17 operational metrics port."""

from __future__ import annotations

from typing import Mapping, Optional, Protocol


class MetricsPort(Protocol):
    """Emit bounded operational counters and observations."""

    def increment(
        self,
        name: str,
        value: float = 1.0,
        dimensions: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Increment a named counter with bounded dimensions."""

    def observe(
        self,
        name: str,
        value: float,
        dimensions: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Record a named observation with bounded dimensions."""
