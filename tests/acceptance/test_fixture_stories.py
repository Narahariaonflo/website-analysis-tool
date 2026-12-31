"""M21 fixture-site acceptance for intake, crawl, agents, and reports."""

from __future__ import annotations

from pathlib import Path

from pytest import MonkeyPatch

from tests.acceptance.conftest import build_test_client
from tests.support.fixture_http import FixtureSiteServer


def _submit(client, url: str, max_pages: int = 1, max_depth: int = 0):
    """Create a run against a fixture URL."""
    return client.post(
        "/api/v1/analysis-runs",
        json={
            "target_url": url,
            "scan_preferences": {"max_pages": max_pages, "max_depth": max_depth},
        },
    )


def test_us001_submit_status_and_validation(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-001: valid submits create runs; invalid URLs are rejected."""
    client, _container = build_test_client(tmp_path, monkeypatch)
    created = _submit(client, fixture_server.url_for("healthy"))
    assert created.status_code == 202
    payload = created.json()
    assert payload["state"] == "ACCEPTED"
    assert payload["applied_preferences"]["max_pages"] == 1

    status = client.get(f"/api/v1/analysis-runs/{payload['run_id']}")
    assert status.status_code == 200
    assert status.json()["state"] in {"COMPLETED", "PARTIAL"}

    invalid = _submit(client, "ftp://example.com")
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"


def test_us001_cross_tenant_status_is_hidden(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-001: another tenant cannot read run metadata."""
    client, container = build_test_client(tmp_path, monkeypatch)
    created = _submit(client, fixture_server.url_for("healthy"))
    run_id = created.json()["run_id"]

    from domain.exceptions.errors import ValidationError

    try:
        container.get_run_status.execute("other-tenant", run_id)
        hidden = False
    except ValidationError:
        hidden = True
    assert hidden is True


def test_us002_unsafe_target_fails_before_browser(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """US-002: SSRF denials fail the run with zero browser captures."""
    from tests.support.snapshot_browser import SnapshotBrowserAdapter

    browser = SnapshotBrowserAdapter()
    client, container = build_test_client(tmp_path, monkeypatch, browser=browser)
    created = _submit(client, "http://169.254.169.254/")
    run_id = created.json()["run_id"]
    status = client.get(f"/api/v1/analysis-runs/{run_id}")
    assert status.json()["state"] == "FAILED"
    assert status.json()["report_ready"] is False
    assert browser.calls == 0
    denied = [
        sample
        for sample in container.metrics.samples
        if sample.name == "policy.denied"
    ]
    assert denied


def test_us003_crawl_limitations_are_explicit(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-003: page limits produce explicit coverage limitations."""
    client, _container = build_test_client(tmp_path, monkeypatch)
    created = _submit(
        client,
        fixture_server.url_for("crawl"),
        max_pages=1,
        max_depth=1,
    )
    run_id = created.json()["run_id"]
    status = client.get(f"/api/v1/analysis-runs/{run_id}")
    preview = client.get(f"/api/v1/analysis-runs/{run_id}/report")
    assert "MAX_PAGES_REACHED" in status.json()["limitations"]
    assert "MAX_PAGES_REACHED" in preview.json()["limitations"]
    assert preview.json()["state"] == "COMPLETED"


def test_us006_to_us009_fixture_agents(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-006–US-009: fixture sites produce evidence-backed agent findings."""
    client, _container = build_test_client(tmp_path, monkeypatch)
    cases = {
        "seo_html": "seo",
        "content_sparse": "content",
        "performance": "performance",
        "links": "broken_link",
        "console": "console",
        "security": "security",
    }
    for fixture_name, category in cases.items():
        created = _submit(client, fixture_server.url_for(fixture_name))
        run_id = created.json()["run_id"]
        preview = client.get(f"/api/v1/analysis-runs/{run_id}/report")
        assert preview.status_code == 200, fixture_name
        body = preview.json()
        if category == "performance":
            measured = body["coverage"].get("lighthouse_measured_urls", [])
            assert measured, fixture_name
        else:
            assert category in body["findings_by_agent"], fixture_name


def test_layout_mobile_fixtures_emit_overflow_heuristics(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """Overflow vs responsive fixtures for deterministic mobile layout checks."""
    client, _container = build_test_client(tmp_path, monkeypatch)

    def _submit_mobile(url: str):
        return client.post(
            "/api/v1/analysis-runs",
            json={
                "target_url": url,
                "scan_preferences": {
                    "max_pages": 1,
                    "max_depth": 0,
                    "device_profile": "mobile",
                },
            },
        )

    overflow_run = _submit_mobile(fixture_server.url_for("layout_mobile_overflow"))
    overflow_preview = client.get(
        f"/api/v1/analysis-runs/{overflow_run.json()['run_id']}/report",
    ).json()
    layout_findings = overflow_preview["findings_by_agent"].get("layout", [])
    overflow_titles = {item["title"] for item in layout_findings}
    assert "Horizontal viewport overflow detected" in overflow_titles
    assert "Mobile vs desktop layout mismatch" in overflow_titles

    ok_run = _submit_mobile(fixture_server.url_for("layout_mobile_ok"))
    ok_preview = client.get(
        f"/api/v1/analysis-runs/{ok_run.json()['run_id']}/report",
    ).json()
    ok_layout = ok_preview["findings_by_agent"].get("layout", [])
    assert not any(
        item["title"] == "Horizontal viewport overflow detected" for item in ok_layout
    )


def test_content_trust_conversion_fixture_heuristics(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """Sparse vs signal-rich fixtures for deterministic content/trust/conversion checks."""
    client, _container = build_test_client(tmp_path, monkeypatch)
    sparse = _submit(client, fixture_server.url_for("content_sparse"))
    sparse_preview = client.get(
        f"/api/v1/analysis-runs/{sparse.json()['run_id']}/report",
    ).json()
    sparse_groups = sparse_preview["findings_by_agent"]
    assert {"content", "trust", "conversion"}.issubset(sparse_groups.keys())
    for category in ("content", "trust", "conversion"):
        for finding in sparse_groups[category]:
            assert "Heuristic judgement" in finding["description"]

    rich = _submit(client, fixture_server.url_for("content_trust_rich"))
    rich_preview = client.get(
        f"/api/v1/analysis-runs/{rich.json()['run_id']}/report",
    ).json()
    blocked = {
        "Unclear or missing value proposition signals",
        "Missing contact information signals",
        "Missing or unclear call to action",
        "Form inputs without labels",
    }
    rich_titles = {
        item["title"]
        for items in rich_preview["findings_by_agent"].values()
        for item in items
    }
    assert not rich_titles.intersection(blocked)


def test_us010_to_us014_report_preview_and_download(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    fixture_server: FixtureSiteServer,
) -> None:
    """US-010–US-014: ranked preview, narrative, and immutable downloads."""
    client, _container = build_test_client(tmp_path, monkeypatch)
    created = _submit(client, fixture_server.url_for("security"))
    run_id = created.json()["run_id"]
    preview = client.get(f"/api/v1/analysis-runs/{run_id}/report").json()
    assert preview["narrative"]
    html = client.get(f"/api/v1/analysis-runs/{run_id}/reports/html")
    markdown = client.get(f"/api/v1/analysis-runs/{run_id}/reports/markdown")
    pdf = client.get(f"/api/v1/analysis-runs/{run_id}/reports/pdf")
    assert html.status_code == 200
    assert markdown.status_code == 200
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")
    assert b"Executive summary" in html.content
    assert "website-health-report_" in html.headers.get(
        "content-disposition",
        html.url,
    ) or "website-health-report_" in str(html.headers)
    first = html.content
    second = client.get(f"/api/v1/analysis-runs/{run_id}/reports/html").content
    assert first == second
    assert "supersecretvalue123" not in first.decode("utf-8")
    assert "supersecretvalue123" not in markdown.content.decode("utf-8")
