"""Deterministic Lighthouse adapter for local/fixture metrics."""

from __future__ import annotations

from typing import Mapping

from ports.outbound.lighthouse import LighthousePort
from ports.outbound.results import LighthouseAuditResult


class MappingLighthouseAdapter(LighthousePort):
    """Return configured metrics for known fixture URLs."""

    def __init__(self, metrics_by_url: Mapping[str, Mapping[str, float]]) -> None:
        """Store fixture metrics keyed by page URL."""
        self._metrics_by_url = {
            url: dict(metrics) for url, metrics in metrics_by_url.items()
        }

    def run_audit(
        self,
        url: str,
        *,
        tenant_id: str = "",
        run_id: str = "",
        device_profile: str = "desktop",
    ) -> LighthouseAuditResult:
        """Return normalized metrics for the requested URL or path token."""
        metrics = dict(self._metrics_by_url.get(url, {}))
        if not metrics:
            for token, values in self._metrics_by_url.items():
                if token and token in url:
                    metrics = dict(values)
                    break
        return LighthouseAuditResult(
            page_url=url,
            metrics=metrics,
            artifact_ref=f"memory://lighthouse/{url}",
        )
