"""DNS lookups and connect attempts made while planning stop at its deadline."""

from __future__ import annotations

from pathlib import Path
import socket
import time

from application.dto.analysis import StartAnalysisRequest
from bootstrap.container import Container
from domain.value_objects.enums import RunState
from tests.support.network_stalls import (
    PUBLIC_ADDRESSES,
    ConnectRecorder,
    StallingResolver,
)
from tests.support.snapshot_browser import SnapshotBrowserAdapter


def _build(tmp_path: Path, monkeypatch, resolver: StallingResolver) -> Container:
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    monkeypatch.setenv("ALLOW_LOOPBACK_TARGETS", "true")
    monkeypatch.setenv("PLANNING_TIMEOUT_SECONDS", "1")
    monkeypatch.setenv("HTTP_PROBE_TIMEOUT_SECONDS", "10")
    return Container.build(resolver=resolver, browser=SnapshotBrowserAdapter())


def _start(container: Container, url: str) -> tuple:
    tenant = container.settings.development_tenant_id
    run = container.start_analysis_run.execute(
        StartAnalysisRequest(tenant, url, 5, 1),
    )
    return tenant, run.run_id


def _plan(container: Container, url: str) -> tuple:
    tenant, run_id = _start(container, url)
    container.validate_analysis_run.execute(tenant, run_id)
    started = time.monotonic()
    container.plan_analysis_run.execute(tenant, run_id)
    elapsed = time.monotonic() - started
    return container.repository.get_run(tenant, run_id), elapsed


def test_connect_attempts_end_with_the_planning_deadline(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """A fetch given up on must not keep dialling each address for 10 s."""
    recorder = ConnectRecorder()
    monkeypatch.setattr(socket, "create_connection", recorder)
    resolver = StallingResolver(99, {"many.test": PUBLIC_ADDRESSES})

    run, elapsed = _plan(_build(tmp_path, monkeypatch, resolver), "http://many.test/")

    assert elapsed < 2.0
    assert "PLANNING_TIMEOUT" in run.summary["limitations"]
    assert recorder.timeouts and max(recorder.timeouts) <= 1.0


def test_dns_that_stops_answering_does_not_delay_the_plan(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The plan is built from the answer planning already has for the host."""
    # Validation and planning's first lookup are answered; all later ones hang.
    resolver = StallingResolver(2)
    try:
        run, elapsed = _plan(
            _build(tmp_path, monkeypatch, resolver),
            "http://127.0.0.1:80/",
        )
    finally:
        resolver.release.set()

    assert elapsed < 2.5
    assert "PLANNING_TIMEOUT" in run.summary["limitations"]
    assert [page.url for page in run.pages] == ["http://127.0.0.1:80/"]


def test_dns_that_never_answers_in_planning_fails_the_run_cleanly(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """With no verdict for the host nothing is planned, and the run still ends."""
    resolver = StallingResolver(1)
    container = _build(tmp_path, monkeypatch, resolver)
    tenant, run_id = _start(container, "http://127.0.0.1:80/")
    started = time.monotonic()
    try:
        container.process_analysis_run.execute(tenant, run_id)
    finally:
        resolver.release.set()
    run = container.repository.get_run(tenant, run_id)

    assert time.monotonic() - started < 3.0
    assert run.state is RunState.FAILED
    assert "PLANNING_TIMEOUT" in run.summary["limitations"]
    assert run.pages == []
