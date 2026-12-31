"""Home-page markup and static asset tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from adapters.inbound.api.app import create_app
from adapters.inbound.ui.home_page import render_home_page
from bootstrap.container import Container


def test_home_page_is_an_inspection_sheet() -> None:
    """Operator UI is a report sheet, not a JSON console."""
    html = render_home_page()
    assert "Website health report" in html
    assert 'id="intake"' in html
    assert "data-poll-timeout-seconds" in html
    assert "/ui/home.css" in html
    assert "/ui/home.js" in html
    assert "Inter" not in html
    assert 'id="coverage"' in html
    assert 'id="output"' not in html


def test_home_assets_are_served() -> None:
    """CSS and JS are mounted beside the HTML page."""
    client = TestClient(create_app(Container.build()))
    page = client.get("/")
    css = client.get("/ui/home.css")
    script = client.get("/ui/home.js")
    assert page.status_code == 200
    assert "Inspect site" in page.text
    assert css.status_code == 200
    assert "font-display" in css.text
    assert script.status_code == 200
    assert "/api/v1/analysis-runs" in script.text
    assert "Scan coverage" in script.text
    assert "Where to change" in script.text
    assert 'class="where"' in script.text
    assert "data-poll-timeout-seconds" in page.text
    assert "Timed out waiting for analysis to finish." not in script.text
    assert "still running past the usual wait" in script.text
    assert "Overall agents:" in script.text
    assert "Current batch:" in script.text
    assert "Site agents:" in script.text
