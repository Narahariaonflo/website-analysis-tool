"""Budget-aware browser evidence collection with pre-persistence masking."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional
from uuid import uuid4

from application.evidence.accessibility_evidence import audit_to_json, mask_audit
from application.resilience.retry import retry_async_operation
from application.security.sensitive_data_masker import SensitiveDataMasker
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import DeviceProfile
from domain.value_objects.operational import RetryPolicy
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.browser import BrowserPort
from ports.outbound.cost_governor import CostGovernorPort
from ports.outbound.errors import OutboundOperationError
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.results import BrowserCaptureRequest, BrowserEvidenceResult


class BrowserEvidenceCollector:
    """Capture, mask, and persist immutable page evidence references."""

    def __init__(
        self,
        browser: BrowserPort,
        artifact_store: ArtifactStorePort,
        cost_governor: CostGovernorPort,
        masker: SensitiveDataMasker,
        logger: StructuredLoggerPort,
        retry_policy: RetryPolicy,
        sleeper: Optional[Callable[[float], Awaitable[None]]] = None,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        """Store injected browser, storage, budget, masking, and retry policy."""
        self._browser = browser
        self._artifact_store = artifact_store
        self._cost_governor = cost_governor
        self._masker = masker
        self._logger = logger
        self._retry_policy = retry_policy
        self._sleeper = sleeper
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def collect(
        self,
        tenant_id: str,
        run_id: str,
        page_url: str,
        device_profile: DeviceProfile,
        capture_screenshot: bool,
        deadline_at: Optional[datetime] = None,
        run_accessibility: bool = False,
        collect_layout_metrics: bool = False,
    ) -> BrowserEvidenceResult:
        """Collect one page of evidence under screenshot budget controls."""
        screenshot_reservation: Optional[str] = None
        companion_screenshot = capture_screenshot and collect_layout_metrics
        budget_limitations: tuple[str, ...] = ()
        if capture_screenshot:
            screenshot_reservation = f"screenshot:{uuid4()}"
            amount = 2.0 if companion_screenshot else 1.0
            decision = self._cost_governor.reserve(
                run_id=run_id,
                reservation_id=screenshot_reservation,
                amounts={"screenshots": amount},
            )
            if not decision.allowed:
                capture_screenshot = False
                companion_screenshot = False
                screenshot_reservation = None
                budget_limitations = ("SCREENSHOT_BUDGET_EXHAUSTED",)
                self._logger.warning(
                    "browser_evidence.screenshot_budget_exhausted",
                    {"tenant_id": tenant_id, "scan_run_id": run_id},
                )

        raw = await self._capture_with_retries(
            tenant_id=tenant_id,
            run_id=run_id,
            page_url=page_url,
            device_profile=device_profile,
            capture_screenshot=capture_screenshot,
            deadline_at=deadline_at,
            run_accessibility=run_accessibility,
            collect_layout_metrics=collect_layout_metrics,
            capture_companion_screenshot=companion_screenshot,
        )
        masked = self._mask_result(raw)
        persisted = self._persist(tenant_id, run_id, masked)

        if screenshot_reservation is not None:
            shot_count = 0.0
            if persisted.screenshot_ref is not None:
                shot_count += 1.0
            if persisted.companion_screenshot_ref is not None:
                shot_count += 1.0
            actual = {"screenshots": shot_count}
            self._cost_governor.reconcile(run_id, screenshot_reservation, actual)
            if capture_screenshot and persisted.screenshot_ref is None:
                self._logger.warning(
                    "browser_evidence.screenshot_gap",
                    {"tenant_id": tenant_id, "scan_run_id": run_id},
                )
        merged_limitations = tuple(
            sorted(set(persisted.limitations) | set(budget_limitations)),
        )
        return replace(persisted, limitations=merged_limitations)

    async def close_run(self, run_id: str) -> None:
        """Release any browser session owned by the run."""
        await self._browser.close_run(run_id)

    async def _capture_with_retries(
        self,
        tenant_id: str,
        run_id: str,
        page_url: str,
        device_profile: DeviceProfile,
        capture_screenshot: bool,
        deadline_at: Optional[datetime],
        run_accessibility: bool,
        collect_layout_metrics: bool,
        capture_companion_screenshot: bool,
    ) -> BrowserEvidenceResult:
        """Retry only classified retryable browser failures with jittered backoff."""
        attempt = {"n": 0}

        async def operation() -> BrowserEvidenceResult:
            attempt["n"] += 1
            request = BrowserCaptureRequest(
                tenant_id=tenant_id,
                run_id=run_id,
                page_url=page_url,
                device_profile=device_profile,
                capture_screenshot=capture_screenshot,
                attempt=attempt["n"],
                run_accessibility=run_accessibility,
                collect_layout_metrics=collect_layout_metrics,
                capture_companion_screenshot=capture_companion_screenshot,
            )
            try:
                return await self._browser.capture_page(request)
            except OutboundOperationError as exc:
                self._logger.error(
                    "browser_evidence.capture_attempt_failed",
                    {
                        "tenant_id": tenant_id,
                        "scan_run_id": run_id,
                        "page_url": page_url,
                        "attempt": attempt["n"],
                        **dict(exc.to_log_context()),
                    },
                )
                raise

        try:
            return await retry_async_operation(
                operation,
                self._retry_policy,
                sleeper=self._sleeper or asyncio.sleep,
                deadline_reached=(
                    None
                    if deadline_at is None
                    else (lambda: self._clock() >= deadline_at)
                ),
            )
        except OutboundOperationError as last_error:
            raise ValidationError(last_error.describe()) from last_error

    def _mask_result(self, result: BrowserEvidenceResult) -> BrowserEvidenceResult:
        """Mask DOM, console, network, href, and audit text before persistence."""
        return replace(
            result,
            accessibility=(
                None
                if result.accessibility is None
                else mask_audit(result.accessibility, self._masker)
            ),
            dom_summary=self._masker.mask_text(result.dom_summary),
            console_events=tuple(
                self._masker.mask_text(event) for event in result.console_events
            ),
            network_events=tuple(
                self._masker.mask_text(event) for event in result.network_events
            ),
            malformed_links=tuple(
                self._masker.mask_text(href) for href in result.malformed_links
            ),
        )

    def _persist(
        self,
        tenant_id: str,
        run_id: str,
        result: BrowserEvidenceResult,
    ) -> BrowserEvidenceResult:
        """Persist text evidence and return immutable storage references."""
        prefix = f"{tenant_id}/{run_id}/{uuid4()}"
        dom_ref = self._artifact_store.save_text(
            f"{prefix}/dom.txt",
            result.dom_summary,
        )
        console_ref = self._artifact_store.save_text(
            f"{prefix}/console.txt",
            "\n".join(result.console_events),
        )
        audit = result.accessibility
        if audit is not None and audit.failure_code is None:
            audit_ref = self._artifact_store.save_text(
                f"{prefix}/accessibility.json",
                audit_to_json(audit),
            )
            audit = replace(audit, artifact_ref=audit_ref)
        return replace(
            result,
            dom_artifact_ref=dom_ref,
            console_artifact_ref=console_ref,
            accessibility=audit,
        )
