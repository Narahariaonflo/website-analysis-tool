"""M21 hardening acceptance for budgets, failures, logs, and metrics."""

from __future__ import annotations

from pathlib import Path

from pytest import MonkeyPatch

from application.limit_services.cost_governor import InMemoryCostGovernor
from tests.acceptance.conftest import build_test_client
from tests.support.fixture_http import FixtureSiteServer
from tests.support.recording_logger import RecordingLogger
from tests.support.snapshot_browser import SnapshotBrowserAdapter


def test_us015_budget_exhaustion_publishes_partial(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-015: screenshot budget exhaustion records a limitation, not a failed run."""
    governor = InMemoryCostGovernor(
        max_pages=50,
        max_depth=4,
        resource_limits={
            "pages": 50,
            "browser_minutes": 20,
            "lighthouse_calls": 10,
            "psi_calls": 10,
            "http_probes": 250,
            "screenshots": 0,
            "llm_calls": 10,
            "llm_tokens": 50000,
            "artifact_bytes": 104857600,
        },
        policy_version="test",
    )
    client, container = build_test_client(
        tmp_path,
        monkeypatch,
        cost_governor=governor,
    )
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": fixture_server.url_for("seo_html"),
            "scan_preferences": {"max_pages": 1, "max_depth": 0},
        },
    )
    run_id = created.json()["run_id"]
    status = client.get(f"/api/v1/analysis-runs/{run_id}").json()
    preview = client.get(f"/api/v1/analysis-runs/{run_id}/report")
    assert status["state"] == "COMPLETED"
    assert status["report_ready"] is True
    assert "SCREENSHOT_BUDGET_EXHAUSTED" in status["limitations"]
    assert status.get("failure") is None
    assert preview.status_code == 200
    assert any(
        sample.name == "budget.exhausted" for sample in container.metrics.samples
    )


def test_us015_no_evidence_fails_without_report(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-015: unrecoverable capture failure with no evidence is FAILED."""
    client, container = build_test_client(
        tmp_path,
        monkeypatch,
        browser=SnapshotBrowserAdapter(fail=True),
    )
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": fixture_server.url_for("healthy"),
            "scan_preferences": {"max_pages": 1, "max_depth": 0},
        },
    )
    run_id = created.json()["run_id"]
    status = client.get(f"/api/v1/analysis-runs/{run_id}").json()
    preview = client.get(f"/api/v1/analysis-runs/{run_id}/report")
    assert status["state"] == "FAILED"
    assert status["report_ready"] is False
    assert preview.status_code == 404
    assert any(
        dict(sample.dimensions).get("outcome") == "FAILED"
        for sample in container.metrics.samples
        if sample.name == "analysis_run.outcome"
    )


def test_us016_logs_correlate_and_reports_mask_secrets(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-016: lifecycle logs include scan_run_id and never leak secrets."""
    logger = RecordingLogger()
    client, container = build_test_client(
        tmp_path,
        monkeypatch,
        logger=logger,
    )
    created = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": fixture_server.url_for("security"),
            "scan_preferences": {"max_pages": 1, "max_depth": 0},
        },
    )
    run_id = created.json()["run_id"]
    markdown = client.get(
        f"/api/v1/analysis-runs/{run_id}/reports/markdown",
    ).content.decode("utf-8")
    correlated = [
        record
        for record in logger.records
        if record.get("scan_run_id") == run_id
    ]
    event_names = {record["event"] for record in correlated}
    assert "analysis_run.accepted" in event_names or "analysis_run.planning" in event_names
    assert "agent_task.started" in event_names
    assert "agent_task.finished" in event_names
    serialized = str(logger.records)
    assert "supersecretvalue123" not in serialized
    assert "supersecretvalue123" not in markdown
    assert all(
        "environment" in dict(sample.dimensions)
        for sample in container.metrics.samples
    )
