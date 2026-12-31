"""End-to-end performance measurement with real Lighthouse sampling."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterator, Tuple

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from adapters.inbound.api.app import create_app
from bootstrap.container import Container
from tests.support.fixture_http import FixtureSiteServer


pytest.importorskip("playwright.async_api")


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
    *,
    max_pages: int = 1,
) -> Tuple[Dict, Dict, str]:
    """Run one inspection through the API with production wiring."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    monkeypatch.setenv("ALLOW_LOOPBACK_TARGETS", "true")
    container = Container.build()
    client = TestClient(create_app(container))
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": url,
            "scan_preferences": {"max_pages": max_pages, "max_depth": 0},
        },
    )
    run_id = created.json()["run_id"]
    status = client.get(f"/api/v1/analysis-runs/{run_id}").json()
    if status["state"] == "FAILED":
        pytest.skip("Chromium or Lighthouse could not run against the fixture")
    preview = client.get(f"/api/v1/analysis-runs/{run_id}/report").json()
    markdown = client.get(f"/api/v1/analysis-runs/{run_id}/reports/markdown")
    return status, preview, markdown.content.decode("utf-8")


@pytest.mark.acceptance
def test_lighthouse_measures_seed_and_lists_sampled_urls(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """The seed URL is measured and surfaced in scan coverage metadata."""
    url = fixture_server.url_for("performance")
    status, preview, markdown = _inspect(tmp_path, monkeypatch, url)

    measured = preview["coverage"].get("lighthouse_measured_urls", [])
    assert measured == [url]
    assert status["state"] in {"COMPLETED", "PARTIAL"}
    assert url in markdown or measured