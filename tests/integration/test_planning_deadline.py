"""Planning has one overall deadline and ends the run cleanly when it passes."""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import RunState
from tests.acceptance.conftest import build_test_client
from tests.support.stall_site import stall_site


_SEED = '<html><title>t</title><a href="/slow">s</a><a href="/next">n</a></html>'
_PAGES = {"/": _SEED, "/next": "<html>next</html>", "/slow": "<html>slow</html>"}
_PROMPT_SECONDS = 4.0


def _plan_and_run(tmp_path: Path, monkeypatch, origin: str, max_depth: int = 2):
    monkeypatch.setenv("PLANNING_TIMEOUT_SECONDS", "1")
    client, container = build_test_client(tmp_path, monkeypatch)
    run_id = client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": f"{origin}/",
            "scan_preferences": {"max_pages": 5, "max_depth": max_depth},
        },
    ).json()["run_id"]
    return container.repository.get_run(container.settings.development_tenant_id, run_id)


@pytest.mark.parametrize(
    "stalled",
    ["/slow", "/robots.txt", "/sitemap.xml"],
    ids=["link-discovery", "robots", "sitemap"],
)
def test_stalled_planning_ends_partial_at_the_deadline(
    tmp_path: Path,
    monkeypatch,
    stalled: str,
) -> None:
    """A site that never answers cannot hold the run in PLANNING."""
    # Depth 2 makes planning expand /slow, so its links are still needed.
    with stall_site(_PAGES, {stalled}) as origin:
        started = time.monotonic()
        run = _plan_and_run(tmp_path, monkeypatch, origin)
        elapsed = time.monotonic() - started

    assert elapsed < _PROMPT_SECONDS
    assert run.state is RunState.PARTIAL
    assert run.failure_reason == "timeout during the analysis"
    assert "PLANNING_TIMEOUT" in run.summary["limitations"]
    assert f"{origin}/" in [page.url for page in run.pages]


def test_planning_within_budget_records_no_timeout(tmp_path: Path, monkeypatch) -> None:
    """A responsive site is unaffected by the deadline."""
    with stall_site(_PAGES) as origin:
        run = _plan_and_run(tmp_path, monkeypatch, origin)

    assert run.state is RunState.COMPLETED
    assert "PLANNING_TIMEOUT" not in run.summary["limitations"]
    assert len(run.pages) == 3


def test_stall_on_a_max_depth_page_is_not_a_gap(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Links of a max-depth page never enter the plan, so losing them costs nothing."""
    with stall_site(_PAGES, {"/slow"}) as origin:
        run = _plan_and_run(tmp_path, monkeypatch, origin, max_depth=1)

    assert "PLANNING_TIMEOUT" not in run.summary["limitations"]
    assert len(run.pages) == 3


def test_planning_timeout_must_be_positive(tmp_path: Path, monkeypatch) -> None:
    """Zero would disable the bound, so startup refuses it."""
    monkeypatch.setenv("PLANNING_TIMEOUT_SECONDS", "0")

    with pytest.raises(ValidationError, match="PLANNING_TIMEOUT_SECONDS"):
        build_test_client(tmp_path, monkeypatch)
