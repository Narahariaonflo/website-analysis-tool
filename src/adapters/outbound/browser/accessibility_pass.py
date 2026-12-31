"""Accessibility step of a page capture; a scan failure never fails the capture."""

from __future__ import annotations

from dataclasses import replace

from ports.outbound.axe import AxePort
from ports.outbound.errors import OutboundOperationError
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.results import AccessibilityAuditResult, BrowserCaptureRequest


async def audit_page(
    axe: AxePort,
    page: object,
    request: BrowserCaptureRequest,
    logger: StructuredLoggerPort,
) -> AccessibilityAuditResult:
    """Scan the captured page, turning a scanner failure into a recorded code."""
    try:
        audit = await axe.scan(page)
    except OutboundOperationError as exc:
        logger.warning(
            "accessibility_scan.failed",
            {
                "tenant_id": request.tenant_id,
                "scan_run_id": request.run_id,
                "page_url": request.page_url,
                **dict(exc.to_log_context()),
            },
        )
        return AccessibilityAuditResult(
            page_url=request.page_url,
            failure_code=exc.code,
        )
    return replace(audit, page_url=request.page_url)
