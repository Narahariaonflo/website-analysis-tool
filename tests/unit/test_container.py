"""Dependency-injection container smoke tests."""

from pathlib import Path

from pytest import MonkeyPatch

from bootstrap.container import Container, _browser_launch_args


def test_container_builds_from_configuration(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """The composition root builds all foundational dependencies."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))

    container = Container.build()

    assert container.settings.database_path == tmp_path / "orca.sqlite3"
    assert container.start_analysis_run is not None
    assert container.validate_analysis_run is not None
    assert container.plan_analysis_run is not None
    assert container.get_run_status is not None
    assert container.publish_run_report is not None
    assert container.browser_evidence_collector is not None
    assert container.agent_execution_coordinator is not None
    assert container.process_analysis_run is not None
    assert container.repository is not None
    assert container.metrics is not None
    assert container.logger is not None
    assert container.artifact_store is not None
    assert container.dispatch_queued_runs is not None
    assert container.run_scan_worker is not None
    assert container.expire_retained_data is not None


def test_browser_launch_args_parse_comma_separated(
    monkeypatch: MonkeyPatch,
) -> None:
    """Docker Chromium flags come from BROWSER_LAUNCH_ARGS."""
    monkeypatch.setenv(
        "BROWSER_LAUNCH_ARGS",
        "--disable-dev-shm-usage,--no-sandbox",
    )
    assert _browser_launch_args() == (
        "--disable-dev-shm-usage",
        "--no-sandbox",
    )

