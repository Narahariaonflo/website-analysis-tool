"""Unit tests for content, trust, and conversion heuristics."""

from pathlib import Path

from application.agent_services.heuristics_agent import HeuristicsAgentService
from application.agents.contracts import AgentTask, PageEvidenceRef
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import AgentKind, Severity
from domain.value_objects.scan import ScanPreferences


def _task(
    html: str,
    *,
    url: str = "https://example.com/",
    discovered_links: tuple[str, ...] = (),
) -> AgentTask:
    return AgentTask(
        run_id="run-heur",
        tenant_id="tenant-a",
        agent_name=AgentKind.HEURISTICS,
        page_target=PageTarget(url=url, depth=0),
        scan_preferences=ScanPreferences(max_pages=1, max_depth=0),
        page_evidence=PageEvidenceRef(
            page_url=url,
            dom_summary=html,
            discovered_links=discovered_links,
        ),
    )


def test_sparse_page_emits_content_trust_and_conversion_heuristics() -> None:
    html = """<html><body>
    <p>Shared footer copy block for heuristic boilerplate detection on fixtures.</p>
    <p>Shared footer copy block for heuristic boilerplate detection on fixtures.</p>
    <form><input name="email" type="email" /><input type="submit" value="Go" /></form>
    </body></html>"""
    result = HeuristicsAgentService().execute(_task(html))
    categories = {finding.category for finding in result.findings}
    assert {"content", "trust", "conversion"}.issubset(categories)
    titles = {finding.title for finding in result.findings}
    assert "Unclear or missing value proposition signals" in titles
    assert "Repeated boilerplate copy" in titles
    assert "Form inputs without labels" in titles
    for finding in result.findings:
        assert finding.evidence
        assert "Heuristic judgement" in finding.description
        assert 0.0 < finding.confidence < 1.0


def test_rich_signals_page_avoids_core_heuristic_findings() -> None:
    fixture = (
        Path(__file__).resolve().parents[2]
        / "fixtures"
        / "sites"
        / "content_trust_rich"
        / "index.html"
    )
    html = fixture.read_text(encoding="utf-8")
    links = (
        "/about-us",
        "/privacy-policy",
        "/case-studies",
        "mailto:hello@example.com",
        "tel:+15550100",
        "/signup",
    )
    result = HeuristicsAgentService().execute(
        _task(html, discovered_links=links),
    )
    assert result.findings == ()


def test_heuristic_severity_and_confidence_are_bounded() -> None:
    result = HeuristicsAgentService().execute(
        _task("<html><body><h1>Home</h1></body></html>"),
    )
    assert result.findings
    for finding in result.findings:
        assert finding.severity in Severity
        assert 0.0 <= finding.confidence <= 1.0