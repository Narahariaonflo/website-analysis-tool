"""Shared acceptance fixtures for M21 fixture-site tests."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, Optional

import pytest
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from adapters.inbound.api.app import create_app
from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from application.limit_services.cost_governor import InMemoryCostGovernor
from bootstrap.container import Container
from tests.support.fixture_http import FixtureSiteServer
from tests.support.recording_logger import RecordingLogger
from tests.support.snapshot_browser import SnapshotBrowserAdapter


@pytest.fixture
def fixture_server() -> Iterator[FixtureSiteServer]:
    """Serve versioned local fixture websites on loopback."""
    server = FixtureSiteServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def build_test_client(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    browser: Optional[SnapshotBrowserAdapter] = None,
    cost_governor: Optional[InMemoryCostGovernor] = None,
    logger: Optional[RecordingLogger] = None,
) -> tuple[TestClient, Container]:
    """Build an API client wired to fixture-safe local adapters."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    monkeypatch.setenv("ALLOW_LOOPBACK_TARGETS", "true")
    monkeypatch.setenv("MAX_PAGES", "5")
    monkeypatch.setenv("MAX_DEPTH", "2")
    container = Container.build(
        browser=browser
        or SnapshotBrowserAdapter(
            console_events_by_path={
                "/console/": ("error: Uncaught TypeError",),
            },
        ),
        cost_governor=cost_governor,
        logger=logger,
        metrics=InMemoryMetricsAdapter("test"),
    )
    return TestClient(create_app(container)), container
