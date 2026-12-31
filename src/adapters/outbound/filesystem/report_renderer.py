"""Local report renderer adapter."""

from __future__ import annotations

from html import escape
from typing import Sequence

from application.reporting.scan_coverage import terminal_report_state
from domain.entities.analysis_run import AnalysisRun, Finding
from domain.services.reporting import build_report_title
from ports.outbound.report_renderer import ReportRendererPort


class SimpleReportRenderer(ReportRendererPort):
    """Render deterministic HTML and Markdown reports."""

    def __init__(self, affected_url_sample_size: int = 5) -> None:
        """Store the human-report affected-URL sample size."""
        self._sample_size = max(int(affected_url_sample_size), 1)

    def render_markdown(self, run: AnalysisRun) -> str:
        """Render the report in Markdown."""
        state = terminal_report_state(run)
        lines = [
            f"# {build_report_title(run)}",
            "",
            f"- Run ID: `{run.run_id}`",
            f"- State: `{state}`",
            f"- Target: `{run.target_url.value}`",
            f"- Planned pages: `{len(run.pages)}`",
            f"- Total findings: `{len(run.findings)}`",
        ]
        lines.extend(_markdown_coverage(run.summary.get("scan_coverage") or {}))
        narrative = run.summary.get("narrative")
        if narrative:
            lines.extend(["", "## Summary", "", str(narrative)])
        limitations = list(run.summary.get("limitations", []))
        if run.failure_reason and run.failure_reason not in limitations:
            limitations.append(run.failure_reason)
        if limitations:
            lines.extend(["", "## Limitations", ""])
            lines.extend(f"- {item}" for item in limitations)
        lines.extend(["", "## Findings", ""])
        if run.findings:
            affected = run.summary.get("affected_urls_by_fingerprint", {})
            scopes = run.summary.get("finding_scopes") or {}
            for finding in run.findings:
                urls = _urls_for(finding, affected)
                scope = (scopes.get(finding.fingerprint) or {}).get("scope", "page")
                samples = urls[: self._sample_size]
                extra = len(urls) - len(samples)
                sample_text = ", ".join(f"`{url}`" for url in samples)
                if extra > 0:
                    sample_text += f" (+{extra} more in structured details)"
                lines.extend(_markdown_finding_meta(finding, scope, len(urls), sample_text))
        else:
            lines.append("No findings are available yet for this run.")
        return "\n".join(lines)

    def render_html(self, run: AnalysisRun) -> str:
        """Render the report in HTML with escaped untrusted content."""
        state = terminal_report_state(run)
        finding_items = "".join(
            _html_finding(run, finding, self._sample_size) for finding in run.findings
        ) or "<li>No findings are available yet for this run.</li>"
        limitations = list(run.summary.get("limitations", []))
        if run.failure_reason and run.failure_reason not in limitations:
            limitations.append(run.failure_reason)
        limitation = ""
        if limitations:
            items = "".join(f"<li>{escape(item)}</li>" for item in limitations)
            limitation = f"<section><h2>Limitations</h2><ul>{items}</ul></section>"
        coverage = _html_coverage(run.summary.get("scan_coverage") or {})
        return (
            "<html><head><title>Website Health Report</title></head><body>"
            f"<h1>{escape(build_report_title(run))}</h1>"
            f"<p>Run ID: {escape(run.run_id)}</p>"
            f"<p>State: {escape(state)}</p>"
            f"<p>Target: {escape(run.target_url.value)}</p>"
            f"<p>Planned pages: {len(run.pages)} | Findings: {len(run.findings)}</p>"
            f"{coverage}{limitation}"
            f"<section><h2>Findings</h2><ul>{finding_items}</ul></section>"
            "</body></html>"
        )


def _markdown_text(text: str) -> str:
    """Keep page markup quoted in a finding from rendering as HTML."""
    return text.replace("<", "&lt;")


def _markdown_finding_meta(
    finding: Finding,
    scope: str,
    url_count: int,
    sample_text: str,
) -> list[str]:
    """Render extended finding fields when present (no layout redesign)."""
    lines = [
        f"### {finding.title}",
        f"- Category: `{finding.category}`",
        f"- Severity: `{finding.severity.value}`",
        f"- Scope: `{scope}`",
        f"- Classification: `{finding.classification.value}`",
        f"- Verification: `{finding.verification_status.value}`",
        f"- Description: {_markdown_text(finding.description)}",
        f"- Affected pages: `{url_count}`",
        f"- Affected URL samples: {sample_text}",
        f"- Location: `{finding.location}`" if finding.location else "",
        f"- Evidence rows: `{len(finding.evidence)}`",
        f"- Evidence sample: {_markdown_text(finding.evidence[0].summary)}",
    ]
    optional = (
        ("Screenshot ref", finding.screenshot_ref),
        ("Reproduction", finding.reproduction_steps),
        ("Business impact", finding.business_impact),
        ("Technical impact", finding.technical_impact),
        ("Recommended fix", finding.recommended_fix),
        ("Detection method", finding.detection_method),
    )
    for label, value in optional:
        if value:
            lines.append(f"- {label}: {_markdown_text(str(value))}")
    lines.extend(
        [
            "- Full evidence remains in HTML details and JSON preview",
            "",
        ],
    )
    return [line for line in lines if line]


def _urls_for(finding: Finding, affected: dict) -> Sequence[str]:
    """Prefer merged affected URLs, then unique evidence page URLs."""
    urls = list(affected.get(finding.fingerprint) or [])
    if urls:
        return urls
    return list(dict.fromkeys(item.page_url for item in finding.evidence))


def _markdown_coverage(coverage: dict) -> list[str]:
    """Render the Scan Coverage section in Markdown."""
    if not coverage:
        return []
    lines = [
        "",
        "## Scan Coverage / Statistics",
        "",
        f"- Planned pages: `{coverage.get('pages_planned', 0)}`",
        f"- Successfully captured/analyzed: `{coverage.get('pages_captured', 0)}`",
        f"- Capture failures: `{coverage.get('pages_failed', 0)}`",
        f"- Batches completed/total: `{coverage.get('batches_completed', 0)}`/"
        f"`{coverage.get('batches_total', 0)}`",
        f"- Batch size: `{coverage.get('batch_size', 0)}`",
        (
            "- Agent tasks completed/failed/skipped: "
            f"`{coverage.get('agent_tasks_completed', 0)}`/"
            f"`{coverage.get('agent_tasks_failed', 0)}`/"
            f"`{coverage.get('agent_tasks_skipped', 0)}`"
            f" of `{coverage.get('agent_tasks_planned', 0)}` planned"
        ),
    ]
    site = coverage.get("site") or {}
    current = coverage.get("current_batch") or {}
    if site or current:
        lines.append(
            "- Site agent tasks vs current batch: "
            f"`{site.get('agent_tasks_completed', 0)}`/"
            f"`{site.get('agent_tasks_planned', 0)}` site, "
            f"`{current.get('agent_tasks_completed', 0)}`/"
            f"`{current.get('agent_tasks_planned', 0)}` current batch"
        )
    timeouts = coverage.get("timeouts") or {}
    if timeouts.get("any"):
        lines.append("- Timeouts: a planning, batch, or website time budget was exceeded")
    batches = coverage.get("batches") or []
    if batches:
        lines.append("- Batches:")
        for item in batches:
            lines.append(
                f"  - Batch {item.get('batch_index')}: "
                f"{item.get('pages_completed')}/{item.get('pages_planned')}",
            )
    return lines


def _html_coverage(coverage: dict) -> str:
    """Render the Scan Coverage section in HTML."""
    if not coverage:
        return ""
    batch_items = "".join(
        (
            "<li>Batch "
            f"{escape(str(item.get('batch_index')))}: "
            f"{escape(str(item.get('pages_completed')))}/"
            f"{escape(str(item.get('pages_planned')))}</li>"
        )
        for item in coverage.get("batches") or []
    )
    batches = f"<ul>{batch_items}</ul>" if batch_items else ""
    return (
        "<section><h2>Scan Coverage / Statistics</h2><ul>"
        f"<li>Planned pages: {escape(str(coverage.get('pages_planned', 0)))}</li>"
        f"<li>Successfully captured/analyzed: {escape(str(coverage.get('pages_captured', 0)))}</li>"
        f"<li>Capture failures: {escape(str(coverage.get('pages_failed', 0)))}</li>"
        "<li>Batches completed/total: "
        f"{escape(str(coverage.get('batches_completed', 0)))}/"
        f"{escape(str(coverage.get('batches_total', 0)))}</li>"
        f"<li>Batch size: {escape(str(coverage.get('batch_size', 0)))}</li>"
        "<li>Agent tasks completed/failed/skipped: "
        f"{escape(str(coverage.get('agent_tasks_completed', 0)))}/"
        f"{escape(str(coverage.get('agent_tasks_failed', 0)))}/"
        f"{escape(str(coverage.get('agent_tasks_skipped', 0)))} of "
        f"{escape(str(coverage.get('agent_tasks_planned', 0)))} planned</li>"
        + _html_scope_lines(coverage)
        + "</ul>"
        + batches
        + "</section>"
    )


def _html_scope_lines(coverage: dict) -> str:
    """Render site vs current-batch and timeout notes."""
    site = coverage.get("site") or {}
    current = coverage.get("current_batch") or {}
    extra = (
        "<li>Site agent tasks vs current batch: "
        f"{escape(str(site.get('agent_tasks_completed', 0)))}/"
        f"{escape(str(site.get('agent_tasks_planned', 0)))} site, "
        f"{escape(str(current.get('agent_tasks_completed', 0)))}/"
        f"{escape(str(current.get('agent_tasks_planned', 0)))} current batch</li>"
    )
    timeouts = coverage.get("timeouts") or {}
    if timeouts.get("any"):
        extra += "<li>Timeouts: a planning, batch, or website time budget was exceeded</li>"
    return extra


def _html_finding(run: AnalysisRun, finding: Finding, sample_size: int) -> str:
    """Render one finding with sampled URLs and a closed full-evidence list."""
    affected = run.summary.get("affected_urls_by_fingerprint", {})
    scopes = run.summary.get("finding_scopes") or {}
    urls = _urls_for(finding, affected)
    samples = urls[:sample_size]
    extra = len(urls) - len(samples)
    scope = (scopes.get(finding.fingerprint) or {}).get("scope", "page")
    sample_text = escape(", ".join(samples))
    if extra > 0:
        sample_text += f" (+{extra} more)"
    details_urls = "".join(f"<li>{escape(url)}</li>" for url in urls)
    details_ev = "".join(
        f"<li>{escape(item.page_url)} — {escape(item.summary)}</li>"
        for item in finding.evidence
    )
    meta = (
        f"<br>Classification: {escape(finding.classification.value)}"
        f"<br>Verification: {escape(finding.verification_status.value)}"
    )
    if finding.location:
        meta += f"<br>Location: {escape(finding.location)}"
    for label, value in (
        ("Screenshot", finding.screenshot_ref),
        ("Reproduction", finding.reproduction_steps),
        ("Business impact", finding.business_impact),
        ("Technical impact", finding.technical_impact),
        ("Recommended fix", finding.recommended_fix),
        ("Detection", finding.detection_method),
    ):
        if value:
            meta += f"<br>{escape(label)}: {escape(str(value))}"
    return (
        "<li><strong>"
        f"{escape(finding.title)}</strong> "
        f"({escape(finding.category)}, {escape(finding.severity.value)}"
        f", {escape(str(scope))})"
        f"<br>{escape(finding.description)}"
        f"{meta}"
        f"<br>Affected pages: {len(urls)}"
        f"<br>Affected URL samples: {sample_text}"
        "<details><summary>All affected URLs and evidence</summary>"
        f"<p>URLs</p><ul>{details_urls}</ul>"
        f"<p>Evidence</p><ul>{details_ev}</ul>"
        "</details></li>"
    )
