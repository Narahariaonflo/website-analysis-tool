"""Malformed hrefs are reported; real Chromium capture of the page continues."""

from __future__ import annotations

import asyncio
from pathlib import Path

from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from bootstrap.container import Container
from domain.value_objects.enums import DeviceProfile, RunState
from application.dto.analysis import StartAnalysisRequest
from ports.outbound.results import BrowserCaptureRequest
from tests.support.open_navigation import loopback_navigation_guard
from tests.support.recording_logger import RecordingLogger
from tests.support.stall_site import stall_site


_PAGE = """<html lang="en"><title>t</title>
<a href="http://[broken/">bracket</a>
<a href="http://host.example:abc/">port</a>
<a href="/ok">ok</a>
</html>"""
_OK_PAGE = """<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>ok</title>
</head>
<body>
<main><h1>OK page</h1><p>Crawl target with enough content for Lighthouse.</p></main>
</body>
</html>"""
_PAGES = {"/": _PAGE, "/ok": _OK_PAGE}


def test_capture_keeps_the_page_and_separates_malformed_links(tmp_path: Path) -> None:
    """One bad href used to fail the whole capture."""
    adapter = PlaywrightBrowserAdapter(
        artifact_store=FilesystemArtifactStore(tmp_path),
        navigation_timeout_ms=10_000,
        max_dom_chars=10_000,
        navigation_guard=loopback_navigation_guard(),
    )

    async def _capture(origin: str):
        request = BrowserCaptureRequest("t", "r", f"{origin}/", DeviceProfile.DESKTOP)
        try:
            return await adapter.capture_page(request)
        finally:
            await adapter.close_run("r")

    with stall_site(_PAGES) as origin:
        result = asyncio.run(_capture(origin))

    assert result.discovered_links == (f"{origin}/ok",)
    assert result.malformed_links == ("http://[broken/", "http://host.example:abc/")


def test_full_run_reports_malformed_links_and_completes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Every planned page is analysed and each bad href becomes a finding."""
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RUNTIME_ENVIRONMENT", "test")
    monkeypatch.setenv("ALLOW_LOOPBACK_TARGETS", "true")
    container = Container.build(
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
    )
    tenant = container.settings.development_tenant_id

    with stall_site(_PAGES) as origin:
        run_id = container.start_analysis_run.execute(
            StartAnalysisRequest(tenant, f"{origin}/", 5, 1),
        ).run_id
        container.process_analysis_run.execute(tenant, run_id)
        run = container.repository.get_run(tenant, run_id)

    assert run.state is RunState.COMPLETED
    assert run.coverage.pages_scanned == 2
    assert not run.summary.get("agent_failures")
    malformed = [item for item in run.findings if item.title == "Malformed link"]
    assert sorted(item.evidence[0].summary for item in malformed) == [
        f"source={origin}/ href=http://[broken/ class=malformed",
        f"source={origin}/ href=http://host.example:abc/ class=malformed",
    ]
