"""Render audit report documents as Markdown."""

from __future__ import annotations

from html import escape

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
    lines.extend(["", "## Prioritised remediation roadmap", ""])
    if document.roadmap:
        for item in document.roadmap:
            lines.append(
                f"{item.rank}. **{_md_text(item.title)}** ({item.severity}) — "
                f"{_md_text(item.action)}",
            )
    else:
        lines.append("_No findings were recorded._")
    lines.extend(
        [
            "",
            "## Methodology",
            "",
            document.methodology,
            "",
            document.typography_note,
            "",
        ],
    )
    if document.methodology_agent_tasks:
        lines.append(document.methodology_agent_tasks)
        lines.append("")
    lines.extend(["", "## Limitations", ""])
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
        f"- Observation: {_md_text(finding.description)}",
    ]
    if view.impact:
        lines.append(f"- Impact: {_md_text(view.impact)}")
    if finding.recommended_fix:
        lines.append(f"- Recommended fix: {_md_text(finding.recommended_fix)}")
    lines.append("- Evidence:")
    for line in view.evidence_lines:
        lines.append(f"  - {_md_text(line)}")
    if finding.screenshot_ref:
        lines.append(f"- Screenshot ref: `{finding.screenshot_ref}`")
    lines.append("")
    return lines


def _md_text(text: str) -> str:
    """Prevent page markup in a finding from being interpreted as HTML."""
    return escape(text, quote=False)