"""Normalize Lighthouse JSON audits into configured metric keys."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Tuple

_AUDIT_TO_METRIC = {
    "largest-contentful-paint": "largest_contentful_paint",
    "cumulative-layout-shift": "cumulative_layout_shift",
    "interaction-to-next-paint": "interaction_to_next_paint",
}


def extract_reported_metrics(report: Mapping[str, Any]) -> Dict[str, float]:
    """Return only metrics Lighthouse reported with a numeric value."""
    audits = report.get("audits") or {}
    metrics: Dict[str, float] = {}
    for audit_id, metric_name in _AUDIT_TO_METRIC.items():
        audit = audits.get(audit_id) or {}
        value = audit.get("numericValue")
        if value is None:
            continue
        try:
            metrics[metric_name] = float(value)
        except (TypeError, ValueError):
            continue
    return metrics


def lighthouse_version(report: Mapping[str, Any]) -> str:
    """Read the Lighthouse version string when present."""
    return str(report.get("lighthouseVersion") or "")