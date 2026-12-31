"""Run the Lighthouse CLI and normalize Core Web Vitals metrics."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Mapping, Optional
from uuid import uuid4

from adapters.outbound.analysis.lighthouse_metrics import (
    extract_reported_metrics,
    lighthouse_version,
)
from application.resilience.retry import retry_operation
from config.performance_settings import PerformanceSettings
from domain.value_objects.operational import RetryPolicy
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.errors import OutboundOperationError
from ports.outbound.lighthouse import LighthousePort
from ports.outbound.policy import TargetPolicyPort
from ports.outbound.results import LighthouseAuditResult


_PROCESS_LOCK = threading.Lock()
_CHROME_FLAGS = (
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--disable-dev-shm-usage",
)


class LighthouseCliAdapter(LighthousePort):
    """Measure LCP, CLS, and INP via a bounded Lighthouse CLI subprocess."""

    def __init__(
        self,
        target_policy: TargetPolicyPort,
        artifact_store: ArtifactStorePort,
        settings: PerformanceSettings,
        retry_policy: RetryPolicy,
    ) -> None:
        """Store policy, persistence, timeout, and retry dependencies."""
        self._target_policy = target_policy
        self._artifact_store = artifact_store
        self._settings = settings
        self._retry_policy = retry_policy

    def run_audit(
        self,
        url: str,
        *,
        tenant_id: str = "",
        run_id: str = "",
        device_profile: str = "desktop",
    ) -> LighthouseAuditResult:
        """Run Lighthouse once for an approved URL and return reported metrics only."""
        self._target_policy.evaluate(url)

        def operation() -> LighthouseAuditResult:
            with _PROCESS_LOCK:
                return self._run_once(url, tenant_id, run_id, device_profile)

        return retry_operation(operation, self._retry_policy)

    def _run_once(
        self,
        url: str,
        tenant_id: str,
        run_id: str,
        device_profile: str,
    ) -> LighthouseAuditResult:
        output = Path(tempfile.gettempdir()) / f"orca-lighthouse-{uuid4()}.json"
        command = [
            self._settings.lighthouse_cli_command,
            "--yes",
            "lighthouse",
            url,
            "--output=json",
            f"--output-path={output}",
            "--quiet",
            *(
                ("--preset=desktop",)
                if device_profile != "mobile"
                else ("--form-factor=mobile",)
            ),
            "--only-audits=largest-contentful-paint,cumulative-layout-shift,interaction-to-next-paint",
            "--blocked-url-patterns=*/favicon.ico",
            f"--max-wait-for-load={min(45, self._settings.lighthouse_timeout_seconds)}",
            f"--chrome-flags={' '.join(_CHROME_FLAGS)}",
        ]
        try:
            try:
                completed = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=self._settings.lighthouse_timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise _failure("LIGHTHOUSE_AUDIT_TIMEOUT", True, exc) from exc
            if completed.returncode != 0 and not output.is_file():
                raise _failure(
                    "LIGHTHOUSE_AUDIT_FAILED",
                    True,
                    RuntimeError((completed.stderr or completed.stdout or "lighthouse failed")[:500]),
                )
            report = json.loads(output.read_text(encoding="utf-8"))
        except OutboundOperationError:
            raise
        except json.JSONDecodeError as exc:
            raise _failure("LIGHTHOUSE_AUDIT_FAILED", True, exc) from exc
        except OSError as exc:
            raise _failure("LIGHTHOUSE_AUDIT_UNAVAILABLE", False, exc) from exc
        finally:
            output.unlink(missing_ok=True)

        metrics = extract_reported_metrics(report)
        lcp_audit = (report.get("audits") or {}).get("largest-contentful-paint") or {}
        if (
            "largest_contentful_paint" not in metrics
            and lcp_audit.get("scoreDisplayMode") == "error"
        ):
            message = str(
                lcp_audit.get("errorMessage") or "missing largest_contentful_paint",
            )
            raise _failure(
                "LIGHTHOUSE_INCOMPLETE_METRICS",
                True,
                RuntimeError(message[:500]),
            )
        artifact_ref = None
        if tenant_id and run_id:
            artifact_ref = self._artifact_store.save_text(
                f"{tenant_id}/{run_id}/lighthouse/{uuid4()}.json",
                json.dumps(report, separators=(",", ":")),
            )
        return LighthouseAuditResult(
            page_url=url,
            metrics=metrics,
            artifact_ref=artifact_ref,
            lighthouse_version=lighthouse_version(report) or None,
        )


def _failure(code: str, retryable: bool, cause: BaseException) -> OutboundOperationError:
    return OutboundOperationError(
        code,
        retryable,
        cause_type=type(cause).__name__,
        cause_message=str(cause)[:500],
        stage="lighthouse",
    )