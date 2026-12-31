"""Unit tests for the SEO agent."""

from application.agent_services.seo_agent import SeoAgentService
from application.agents.contracts import AgentTask, PageEvidenceRef
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import AgentKind
from domain.value_objects.scan import ScanPreferences
from ports.outbound.results import (
    AccessibilityAuditResult,
    AccessibilityViolation,
)


def _task(
    html: str,
    *,
    url: str = "https://example.com/",
    audit: AccessibilityAuditResult | None = None,
) -> AgentTask:
    return AgentTask(
        run_id="run-a",
        tenant_id="tenant-a",
        agent_name=AgentKind.SEO,
        page_target=PageTarget(url=url, depth=0),
        scan_preferences=ScanPreferences(max_pages=1, max_depth=0),
        page_evidence=PageEvidenceRef(
            page_url=url,
            dom_summary=html,
            accessibility=audit,
        ),
    )


def test_seo_agent_reports_missing_title_and_canonical() -> None:
    """Missing title/canonical signals should create evidence-backed findings."""
    result = SeoAgentService().execute(
        _task("<html><body><h1>Hi</h1></body></html>"),
    )

    titles = {finding.title for finding in result.findings}
    assert "Missing document title" in titles
    assert "Missing canonical link" in titles
    assert all(finding.evidence for finding in result.findings)


def test_seo_agent_reports_extended_metadata_gaps() -> None:
    """Gap page should surface meta, social, robots, alt, and structured data issues."""
    html = """<html><head>
      <meta name="robots" content="noindex,follow" />
    </head><body>
      <h1>One</h1><h3>Skipped</h3>
      <img src="/x.png" width="10" height="10" />
    </body></html>"""
    result = SeoAgentService().execute(_task(html))
    titles = {finding.title for finding in result.findings}
    assert "Missing meta description" in titles
    assert "Skipped heading level" in titles
    assert "Incomplete Open Graph tags" in titles
    assert "Page blocks indexing" in titles
    assert "Images missing alt text (SEO)" in titles
    assert "No structured data detected" in titles


def test_seo_agent_skips_image_alt_when_accessibility_reports_rule() -> None:
    """Do not duplicate accessibility image-alt violations."""
    html = '<html><body><img src="/x.png" /></body></html>'
    audit = AccessibilityAuditResult(
        page_url="https://example.com/",
        violations=(
            AccessibilityViolation(
                rule_id="image-alt",
                impact="critical",
                target="img",
                summary="Images must have alternate text",
                html="<img src>",
                detail="",
            ),
        ),
    )
    result = SeoAgentService().execute(_task(html, audit=audit))
    assert not any("alt" in finding.title.lower() for finding in result.findings)


def test_seo_rich_page_has_no_false_positive_core_findings() -> None:
    """A well-instrumented page should not raise the core SEO findings."""
    html = """<!DOCTYPE html>
    <html lang="en"><head>
      <title>Rich</title>
      <meta name="description" content="A complete SEO fixture page." />
      <link rel="canonical" href="https://example.com/rich" />
      <meta property="og:title" content="Rich" />
      <meta property="og:description" content="Summary" />
      <meta property="og:url" content="https://example.com/rich" />
      <meta name="twitter:card" content="summary" />
      <script type="application/ld+json">{"@context":"https://schema.org","@type":"WebPage","name":"Rich"}</script>
    </head><body>
      <h1>Rich</h1><h2>Section</h2>
      <img src="/logo.png" alt="Logo" />
    </body></html>"""
    result = SeoAgentService().execute(_task(html))
    assert result.findings == ()