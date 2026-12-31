"""Integration tests for the Lighthouse CLI adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from adapters.outbound.analysis.lighthouse_cli import LighthouseCliAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from application.limit_services.cost_governor import InMemoryCostGovernor
from config.performance_settings import PerformanceSettings
from domain.value_objects.operational import RetryPolicy
from tests.support.fixture_http import FixtureSiteServer


class AllowAllPolicy:
    """Allow loopback fixture targets in integration tests."""

    def evaluate(self, target_url: str) -> object:
        from domain.value_objects.operational import PolicyDecision

        return PolicyDecision(allowed=True, code="TARGET_ALLOWED")


@pytest.fixture
def fixture_server() -> Iterator[FixtureSiteServer]:
    """Serve versioned local fixture websites on loopback."""
    server = FixtureSiteServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.mark.integration
def test_lighthouse_cli_reports_lcp_and_cls(
    fixture_server: FixtureSiteServer,
    tmp_path: Path,
) -> None:
    """Real Lighthouse run returns numeric LCP/CLS without invented INP."""
    store = FilesystemArtifactStore(tmp_path / "artifacts")
    settings = PerformanceSettings(
        lighthouse_timeout_seconds=120,
        max_lighthouse_pages_per_run=1,
        max_lighthouse_tasks_in_flight=1,
        lighthouse_cli_command="npx",
    )
    adapter = LighthouseCliAdapter(
        target_policy=AllowAllPolicy(),
        artifact_store=store,
        settings=settings,
        retry_policy=RetryPolicy(
            max_retries=3,
            base_delay_ms=250,
            max_delay_ms=1000,
            jitter_ratio=0.0,
        ),
    )
    url = fixture_server.url_for("performance")
    result = adapter.run_audit(
        url,
        tenant_id="tenant",
        run_id="run",
        device_profile="desktop",
    )
    assert result.metrics.get("largest_contentful_paint", 0) > 0
    assert "cumulative_layout_shift" in result.metrics
    assert "interaction_to_next_paint" not in result.metrics
    assert result.artifact_ref is not None