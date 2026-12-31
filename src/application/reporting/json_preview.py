"""Structured JSON report preview (full evidence retained)."""

from __future__ import annotations

from typing import Any, Dict, List

from application.reporting.evidence_preview import evidence_row_preview
from application.reporting.scan_coverage import terminal_report_state
from domain.entities.analysis_run import AnalysisRun, Finding


def build_report_preview(run: AnalysisRun, sample_size: int) -> Dict[str, Any]:
    """Shape a terminal run for the preview API without dropping evidence."""
    limit = max(int(sample_size), 1)
    findings_by_agent: Dict[str, List[Dict[str, Any]]] = {}
    affected = run.summary.get("affected_urls_by_fingerprint") or {}
    for finding in run.findings:
        findings_by_agent.setdefault(finding.category, []).append(
            _finding_preview(finding, affected, limit),
        )
    return {
        "run_id": run.run_id,
        "state": terminal_report_state(run),
        "target_url": run.target_url.value,
        "narrative": run.summary.get("narrative"),
        "findings_by_agent": findings_by_agent,
        "coverage": dict(run.summary.get("scan_coverage") or {}),
        "limitations": list(run.summary.get("limitations", [])),
        "links": {
            "html_download": f"/api/v1/analysis-runs/{run.run_id}/reports/html",
            "markdown_download": (
                f"/api/v1/analysis-runs/{run.run_id}/reports/markdown"
            ),
            "pdf_download": f"/api/v1/analysis-runs/{run.run_id}/reports/pdf",
        },
    }


def _finding_preview(
    finding: Finding,
    affected: Dict[str, Any],
    sample_size: int,
) -> Dict[str, Any]:
    """Serialize one finding including every evidence row."""
    urls = list(affected.get(finding.fingerprint) or [])
    if not urls:
        urls = list(dict.fromkeys(item.page_url for item in finding.evidence))
    rows = [evidence_row_preview(item) for item in finding.evidence]
    return {
        "title": finding.title,
        "severity": finding.severity.value,
        "description": finding.description,
        "fingerprint": finding.fingerprint,
        "page_url": finding.evidence[0].page_url,
        "affected_url_count": len(urls),
        "affected_url_samples": urls[:sample_size],
        "location": finding.location,
        "classification": finding.classification.value,
        "screenshot_ref": finding.screenshot_ref,
        "reproduction_steps": finding.reproduction_steps,
        "business_impact": finding.business_impact,
        "technical_impact": finding.technical_impact,
        "recommended_fix": finding.recommended_fix,
        "detection_method": finding.detection_method,
        "verification_status": finding.verification_status.value,
        "evidence_summary": finding.evidence[0].summary,
        "evidence": rows,
    }
