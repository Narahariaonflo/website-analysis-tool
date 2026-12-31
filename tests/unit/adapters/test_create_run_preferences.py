"""Create-run preference mapping tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from adapters.inbound.api.app import create_app
from bootstrap.container import Container


def test_omitted_max_pages_uses_the_site_ceiling(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Auto page cap is MAX_PAGES_CEILING, not 1 and not MAX_PAGES 10."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    client = TestClient(create_app(Container.build()))
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": "https://example.com/",
            "scan_preferences": {"max_depth": 0},
        },
    )
    assert created.status_code == 202
    assert created.json()["applied_preferences"]["max_pages"] == 100


def test_max_pages_above_ceiling_is_rejected(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Request max_pages may not exceed MAX_PAGES_CEILING."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    client = TestClient(create_app(Container.build()))
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": "https://example.com/",
            "scan_preferences": {"max_pages": 101, "max_depth": 0},
        },
    )
    assert created.status_code == 400
    assert created.json()["error"]["code"] == "VALIDATION_ERROR"
