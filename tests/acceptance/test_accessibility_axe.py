"""End-to-end accessibility results with real Chromium and real axe-core."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from adapters.inbound.api.app import create_app
from bootstrap.container import Container
from tests.support.fixture_http import FixtureSiteServer


pytest.importorskip("playwright.async_api")

_PREFIX = "Accessibility violation: "
_AUTOMATED_ONLY = "ACCESSIBILITY_AUTOMATED_ONLY_NOT_MANUAL_WCAG"
_EXPECTED_RULES = {
    "aria-hidden-focus",
    "aria-roles",
    "button-name",
    "color-contrast",
    "image-alt",
    "label",
    "link-name",
    "select-name",
    "tabindex",
}


@pytest.fixture
def fixture_server() -> Iterator[FixtureSiteServer]:
    """Serve versioned local fixture websites on loopback."""
    server = FixtureSiteServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _inspect(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    url: str,
) -> Tuple[Dict[str, Any], Dict[str, Any], Container, str]:
    """Run one page through the API with the production browser wiring."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    monkeypatch.setenv("ALLOW_LOOPBACK_TARGETS", "true")
    container = Container.build()
    client = TestClient(create_app(container))
    created = client.post(
        "/api/v1/analysis-runs",
        json={"target_url": url, "scan_preferences": {"max_pages": 1, "max_depth": 0}},
    )
    run_id = created.json()["run_id"]
    status = client.get(f"/api/v1/analysis-runs/{run_id}").json()
    if status["state"] == "FAILED":
        pytest.skip("Chromium is not installed or could not load the fixture")
    preview = client.get(f"/api/v1/analysis-runs/{run_id}/report").json()
    markdown = client.get(f"/api/v1/analysis-runs/{run_id}/reports/markdown")
    return status, preview, container, markdown.content.decode("utf-8")


def test_known_violations_become_evidence_backed_findings(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """Contrast, name, label, ARIA, and keyboard rules reach the report."""
    url = fixture_server.url_for("accessibility")

    status, preview, _container, markdown = _inspect(tmp_path, monkeypatch, url)

    findings = {
        item["title"].removeprefix(_PREFIX): item
        for item in preview["findings_by_agent"]["accessibility"]
    }
    assert _EXPECTED_RULES <= set(findings)
    assert status["state"] == "COMPLETED"
    assert _AUTOMATED_ONLY in status["limitations"]
    for finding in findings.values():
        assert finding["page_url"] == url
        assert finding["severity"] in {"critical", "high", "medium", "low"}
        assert "not a manual WCAG assessment" in finding["description"]
    contrast = findings["color-contrast"]
    assert contrast["severity"] == "high"
    assert contrast["location"] == "p"
    assert "1.4.3" in contrast["description"]
    assert "contrast ratio" in contrast["evidence_summary"]
    assert "<p style=" in contrast["evidence_summary"]
    assert "not a WCAG success criterion" in findings["tabindex"]["description"]
    artifact = Path(contrast["evidence"][0]["artifact_ref"]).read_text("utf-8")
    assert '"engine_version":"4.14.1"' in artifact
    assert "&lt;p style=" in markdown
    assert "<p style=" not in markdown


def test_accessible_page_has_no_findings_but_is_not_called_compliant(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """A clean scan is reported as automated only."""
    url = fixture_server.url_for("accessibility_clean")

    status, preview, _container, _markdown = _inspect(tmp_path, monkeypatch, url)

    assert "accessibility" not in preview["findings_by_agent"]
    assert status["state"] == "COMPLETED"
    assert _AUTOMATED_ONLY in status["limitations"]
    assert not [
        item for item in status["limitations"] if item.startswith("ACCESSIBILITY_SCAN")
    ]


def test_scan_failure_is_a_limitation_and_keeps_the_audit(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """When axe cannot run, the run is PARTIAL and other agents still report."""
    from adapters.outbound.analysis.axe_core_scanner import AxeCoreScanner

    async def _boom(self: AxeCoreScanner, page: object, engine: str) -> None:
        raise RuntimeError("injected axe failure")

    monkeypatch.setattr(AxeCoreScanner, "_run", _boom)
    url = fixture_server.url_for("accessibility")

    status, preview, _container, _markdown = _inspect(tmp_path, monkeypatch, url)

    assert status["state"] == "PARTIAL"
    assert f"ACCESSIBILITY_SCAN_FAILED:{url}" in status["limitations"]
    assert _AUTOMATED_ONLY not in status["limitations"]
    assert "accessibility" not in preview["findings_by_agent"]
    assert "security" in preview["findings_by_agent"]
