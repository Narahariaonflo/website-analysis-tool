"""Operational health, readiness, and metrics endpoint tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from adapters.inbound.api.app import create_app
from bootstrap.container import Container


def test_live_ready_and_metrics_endpoints(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Liveness has no dependencies; readiness pings stores; metrics are text."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    client = TestClient(create_app(Container.build()))

    live = client.get("/health/live")
    ready = client.get("/health/ready")
    metrics = client.get("/metrics")

    assert live.status_code == 200
    assert live.json() == {"status": "live"}
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}
    assert metrics.status_code == 200
    assert "text/plain" in metrics.headers["content-type"]


def test_ready_returns_not_ready_when_store_ping_fails(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Readiness fails closed without leaking dependency details."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    container = Container.build()

    def boom() -> None:
        raise RuntimeError("store down")

    container.repository.ping = boom  # type: ignore[method-assign]
    client = TestClient(create_app(container))
    ready = client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json() == {"status": "not-ready"}

