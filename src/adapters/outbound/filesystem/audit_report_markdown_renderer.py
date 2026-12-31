"""Render audit report documents as Markdown."""

from __future__ import annotations

from application.reporting.audit_report_composition import AuditReportDocument, FindingView
from application.reporting.audit_report_sections import SECTION_TITLES


def render_audit_markdown(document: AuditReportDocument) -> str:
    """Return Markdown suitable for download artifacts."""
    lines = [
        f"# {document.title}",
        "",
        f"- Run ID: `{document.run_id}`",
        f"- State: `{document.terminal_state}`",
        f"- Target: `{document.target_url}`",
        f"- Generated: `{document.generated_at}`",
        "",
        "## Executive summary",
        "",
        document.executive_summary,
        "",
        "## Overall verdict",
        "",
        document.overall_verdict,
        "",
        "## Website overview",
        "",
        document.website_overview,
        "",
        "## Pages inspected",
        "",
    ]
    if document.pages_inspected:
        lines.extend(f"- `{url}`" for url in document.pages_inspected)
    else:
        lines.append("- No page targets were queued.")
    lines.extend(["", "## Category assessments", ""])
    for score in document.category_scores:
        lines.append(f"### {score.title}")
        lines.append(f"- Assessment: {score.headline}")
        lines.append(f"- Detail: {score.detail}")
        lines.append("")
    for section_id, findings in document.section_findings.items():
        title = SECTION_TITLES.get(section_id, section_id)
        lines.extend(["", f"## {title}", ""])
        if findings:
            for view in findings:
                lines.extend(_finding_md(view))
        else:
            lines.append("_Reviewed; no findings recorded._")
    if document.other_findings:
        lines.extend(["", "## Additional technical findings", ""])
        for view in document.other_findings:
            lines.extend(_finding_md(view))
    lines.extend(["", "## Prioritised recommendations", ""])
    if document.recommendations:
        for rank, view in document.recommendations:
            fix = view.finding.recommended_fix or "See finding observation."
            lines.append(f"{rank}. **{view.finding.title}** — {fix}")
    else:
        lines.append("_No explicit recommendations attached._")
    lines.extend(
        [
            "",
            "## Methodology",
            "",
            document.methodology,
            "",
            "## Limitations",
            "",
        ],
    )
    if document.limitations:
        lines.extend(f"- {item}" for item in document.limitations)
    else:
        lines.append("- None recorded.")
    return "\n".join(lines)


def _finding_md(view: FindingView) -> list[str]:
    finding = view.finding
    nature = "Heuristic judgement" if view.is_heuristic else "Verified / rule-based"
    lines = [
        f"### {finding.title}",
        f"- Severity: `{finding.severity.value}`",
        f"- Nature: {nature}",
        f"- Confidence: `{finding.confidence:.0%}`",
        f"- Verification: `{finding.verification_status.value}`",
        f"- Observation: {finding.description}",
    ]
    if view.impact:
        lines.append(f"- Impact: {view.impact}")
    if finding.recommended_fix:
        lines.append(f"- Recommended fix: {finding.recommended_fix}")
    lines.append("- Evidence:")
    for line in view.evidence_lines:
        lines.append(f"  - {line}")
    if finding.screenshot_ref:
        lines.append(f"- Screenshot ref: `{finding.screenshot_ref}`")
    lines.append("")
    return lines