"""Axe accessibility port."""

from __future__ import annotations

from typing import Protocol

from ports.outbound.results import AccessibilityAuditResult


class AxePort(Protocol):
    """Interface for automated accessibility scans of a rendered page."""

    async def scan(self, page: object) -> AccessibilityAuditResult:
        """Audit the live page handle owned by the browser adapter.

        The handle is opaque here so the contract stays provider-independent.
        Failures raise ``OutboundOperationError``; no result is invented.
        """
