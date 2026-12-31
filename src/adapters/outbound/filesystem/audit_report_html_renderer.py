"""Render audit report documents as self-contained HTML."""

from __future__ import annotations

from html import escape
from adapters.outbound.filesystem.audit_report_styles import AUDIT_REPORT_CSS
from application.reporting.audit_report_composition import (
    AuditReportDocument,
    CategoryScore,
    FindingView,
)
from application.reporting.audit_report_sections import SECTION_TITLES


def render_audit_html(document: AuditReportDocument) -> str:
    """Return a complete HTML page with embedded styles."""
    body = "".join(
        (
            _cover(document),
            _section("Executive summary", f"<p>{escape(document.executive_summary)}</p>"),
            _section("Overall verdict", f'<div class="verdict"><p>{escape(document.overall_verdict)}</p></div>'),
            _section("Website overview", f"<p>{escape(document.website_overview)}</p>"),
            _pages_inspected(document),
            _category_scores_table(document.category_scores),
            _category_sections(document),
            _other_findings(document),
            _roadmap(document),
            _methodology(document),
            _limitations(document),
        ),
    )
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<title>"
        f"{escape(document.title)}</title>"
        f"<style>{document.font_face_css}{AUDIT_REPORT_CSS}</style></head><body><div class=\"sheet\">"
        f"{body}</div></body></html>"
    )


def _cover(document: AuditReportDocument) -> str:
    return (
        "<header class=\"cover\">"
        f"<h1>{escape(document.title)}</h1>"
        "<p class=\"meta\">"
        f"Run <code>{escape(document.run_id)}</code> · "
        f"State: {escape(document.terminal_state)} · "
        f"Generated {escape(document.generated_at)}</p>"
        f"<p class=\"meta\">Target: {escape(document.target_url)}</p>"
        "</header>"
    )


def _section(title: str, inner: str) -> str:
    return f"<section><h2>{escape(title)}</h2>{inner}</section>"


def _pages_inspected(document: AuditReportDocument) -> str:
    if not document.pages_inspected:
        return _section("Pages inspected", "<p>No page targets were queued.</p>")
    items = "".join(f"<li>{escape(url)}</li>" for url in document.pages_inspected)
    coverage = document.coverage
    stats = (
        f"<p>Captured {escape(str(coverage.get('pages_captured', 0)))} of "
        f"{escape(str(coverage.get('pages_planned', 0)))} planned page(s).</p>"
    )
    return _section("Pages inspected", stats + f"<ul>{items}</ul>")


def _category_scores_table(scores: tuple[CategoryScore, ...]) -> str:
    rows = "".join(
        (
            "<tr>"
            f"<td>{escape(score.title)}</td>"
            f"<td>{escape(score.headline)}</td>"
            f"<td>{escape(score.detail)}</td>"
            "</tr>"
        )
        for score in scores
    )
    table = (
        "<table class=\"scores\"><thead><tr>"
        "<th>Category</th><th>Assessment</th><th>Detail</th>"
        f"</tr></thead><tbody>{rows}</tbody></table>"
    )
    return _section("Category assessments", table)


def _category_sections(document: AuditReportDocument) -> str:
    chunks = []
    for section_id, findings in document.section_findings.items():
        title = SECTION_TITLES.get(section_id, section_id)
        if findings:
            inner = "".join(_finding_html(view) for view in findings)
        else:
            inner = "<p>Reviewed for this run; no findings were recorded in this category.</p>"
        chunks.append(_section(title, inner))
    return "".join(chunks)


def _other_findings(document: AuditReportDocument) -> str:
    if not document.other_findings:
        return ""
    inner = "".join(_finding_html(view) for view in document.other_findings)
    return _section("Additional technical findings", inner)


def _finding_html(view: FindingView) -> str:
    finding = view.finding
    nature = "Heuristic judgement" if view.is_heuristic else "Verified / rule-based check"
    conf = f"{finding.confidence:.0%} confidence"
    ev = "".join(f"<li>{escape(line)}</li>" for line in view.evidence_lines)
    urls = "".join(f"<li>{escape(url)}</li>" for url in view.affected_urls)
    impact = (
        f"<p><strong>Impact:</strong> {escape(view.impact)}</p>" if view.impact else ""
    )
    fix = (
        f"<p><strong>Recommended fix:</strong> {escape(finding.recommended_fix)}</p>"
        if finding.recommended_fix
        else ""
    )
    shot = ""
    if view.screenshot_embed:
        shot = f"<p><img src=\"{view.screenshot_embed}\" alt=\"Screenshot evidence\"></p>"
    elif finding.screenshot_ref and not view.screenshot_embed:
        shot = (
            f"<p class=\"meta\">Screenshot or evidence artifact reference: "
            f"{escape(finding.screenshot_ref)} (not embedded as an image).</p>"
        )
    return (
        "<article class=\"finding\">"
        f"<h3>{escape(finding.title)}</h3>"
        f"<p><span class=\"tag\">{escape(nature)}</span>"
        f"<span class=\"sev\">{escape(finding.severity.value)}</span> · "
        f"{escape(conf)} · Verification: {escape(finding.verification_status.value)}</p>"
        f"<p><strong>Observation:</strong> {escape(view.observation)}</p>"
        f"{impact}{fix}"
        f"<p><strong>Evidence:</strong></p><ul>{ev}</ul>"
        f"<details><summary>Affected URLs</summary><ul>{urls}</ul></details>"
        f"{shot}</article>"
    )


def _roadmap(document: AuditReportDocument) -> str:
    if not document.roadmap:
        return _section(
            "Prioritised remediation roadmap",
            "<p>No findings were recorded; the roadmap is empty.</p>",
        )
    rows = "".join(
        (
            "<tr>"
            f"<td>{item.rank}</td>"
            f"<td>{escape(item.title)}</td>"
            f"<td>{escape(item.severity)}</td>"
            f"<td>{escape(item.action)}</td>"
            "</tr>"
        )
        for item in document.roadmap
    )
    table = (
        "<table class=\"scores\"><thead><tr>"
        "<th>#</th><th>Finding</th><th>Severity</th><th>Recommended action</th>"
        f"</tr></thead><tbody>{rows}</tbody></table>"
    )
    return _section("Prioritised remediation roadmap", table)


def _methodology(document: AuditReportDocument) -> str:
    parts = [
        f"<p>{escape(document.methodology)}</p>",
        f"<p>{escape(document.typography_note)}</p>",
    ]
    if document.methodology_agent_tasks:
        parts.append(f"<p>{escape(document.methodology_agent_tasks)}</p>")
    return _section("Methodology", "".join(parts))


def _limitations(document: AuditReportDocument) -> str:
    if not document.limitations:
        return _section("Limitations", "<p>No limitations were recorded.</p>")
    items = "".join(f"<li>{escape(item)}</li>" for item in document.limitations)
    return _section("Limitations", f"<ul>{items}</ul>")