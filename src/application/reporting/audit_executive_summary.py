"""Deterministic executive summary text for audit reports."""

from __future__ import annotations

from typing import List, Sequence

from domain.entities.analysis_run import Finding
from domain.value_objects.enums import Severity


def build_executive_summary(
    findings: Sequence[Finding],
    limitations: Sequence[str],
) -> str:
    """Summarise the run and name critical and high findings by title."""
    if not findings:
        base = "No evidence-backed findings were produced for this run."
    else:
        critical = [f for f in findings if f.severity is Severity.CRITICAL]
        high = [f for f in findings if f.severity is Severity.HIGH]
        base = (
            f"This inspection recorded {len(findings)} finding(s)"
            f" ({len(critical)} critical, {len(high)} high)."
        )
        parts: List[str] = [base]
        if critical:
            parts.append(
                "Critical: "
                + "; ".join(_title_list(critical)),
            )
        if high:
            parts.append(
                "High: "
                + "; ".join(_title_list(high)),
            )
        base = " ".join(parts)
    if limitations:
        return f"{base} Limitations: {', '.join(limitations)}."
    return base


def _title_list(findings: Sequence[Finding]) -> List[str]:
    """Stable unique titles for summary sentences."""
    seen: set[str] = set()
    ordered: List[str] = []
    for finding in findings:
        title = finding.title.strip()
        if title and title not in seen:
            seen.add(title)
            ordered.append(title)
    return ordered