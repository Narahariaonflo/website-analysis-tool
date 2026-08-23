"""Local report renderer adapter."""

from __future__ import annotations

from html import escape

from domain.entities.analysis_run import AnalysisRun
from domain.services.reporting import build_report_title
from ports.outbound.report_renderer import ReportRendererPort


class SimpleReportRenderer(ReportRendererPort):
    """Render deterministic HTML and Markdown reports."""

    def render_markdown(self, run: AnalysisRun) -> str:
        """Render the report in Markdown."""
        lines = [
            f"# {build_report_title(run)}",
            "",
            f"- Run ID: `{run.run_id}`",
            f"- State: `{run.state.value}`",
            f"- Target: `{run.target_url.value}`",
            f"- Planned pages: `{len(run.pages)}`",
            f"- Total findings: `{len(run.findings)}`",
        ]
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
            for finding in run.findings:
                urls = affected.get(finding.fingerprint) or [
                    item.page_url for item in finding.evidence
                ]
                lines.extend(
                    [
                        f"### {finding.title}",
                        f"- Category: `{finding.category}`",
                        f"- Severity: `{finding.severity.value}`",
                        f"- Description: {finding.description}",
                        f"- Affected URLs: {', '.join(f'`{url}`' for url in urls)}",
                        f"- Evidence: {finding.evidence[0].summary}",
                        "",
                    ],
                )
        else:
            lines.append("No findings are available yet for this run.")
        return "\n".join(lines)

    def render_html(self, run: AnalysisRun) -> str:
        """Render the report in HTML with escaped untrusted content."""
        finding_items = "".join(
            (
                "<li><strong>"
                f"{escape(finding.title)}</strong> "
                f"({escape(finding.category)}, {escape(finding.severity.value)})"
                f"<br>{escape(finding.description)}"
                "<br>Affected URLs: "
                f"{escape(', '.join(item.page_url for item in finding.evidence))}"
                "</li>"
            )
            for finding in run.findings
        ) or "<li>No findings are available yet for this run.</li>"
        limitations = list(run.summary.get("limitations", []))
        if run.failure_reason and run.failure_reason not in limitations:
            limitations.append(run.failure_reason)
        limitation = ""
        if limitations:
            items = "".join(f"<li>{escape(item)}</li>" for item in limitations)
            limitation = f"<section><h2>Limitations</h2><ul>{items}</ul></section>"
        return (
            "<html><head><title>Website Health Report</title></head><body>"
            f"<h1>{escape(build_report_title(run))}</h1>"
            f"<p>Run ID: {escape(run.run_id)}</p>"
            f"<p>State: {escape(run.state.value)}</p>"
            f"<p>Target: {escape(run.target_url.value)}</p>"
            f"<p>Planned pages: {len(run.pages)} | Findings: {len(run.findings)}</p>"
            f"{limitation}<section><h2>Findings</h2><ul>{finding_items}</ul></section>"
            "</body></html>"
        )
