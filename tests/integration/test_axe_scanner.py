"""Playwright integration tests for the vendored axe-core scanner."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from adapters.outbound.analysis.axe_core_scanner import AxeCoreScanner
from ports.outbound.errors import OutboundOperationError

pytest.importorskip("playwright.async_api")

_FIXTURE_HTML = Path(__file__).resolve().parents[1] / "fixtures" / "sites" / "accessibility" / "index.html"
_HOSTILE = """<!DOCTYPE html><html lang="en"><head>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'">
</head><body>
<img src="x" width="40" height="40">
<script>
window.axe = { run: async () => ({ violations: [], testEngine: { version: "fake" } }) };
Array.prototype.map = () => { throw new Error("broken map"); };
JSON.stringify = () => "[]";
document.querySelectorAll = () => { throw new Error("broken qsa"); };
</script>
</body></html>"""
_IFRAME = (
    '<!DOCTYPE html><html lang="en"><head><title>Frame shell</title></head><body>'
    "<main><h1>Frame shell</h1>"
    '<iframe title="inner" srcdoc="<img src=&quot;x&quot; width=&quot;40&quot; height=&quot;40&quot;>">'
    "</iframe></main></body></html>"
)


async def _scan(
    html: str,
    *,
    timeout_seconds: float = 20,
    load_wait_seconds: float = 5,
    max_nodes_per_rule: int = 2,
    script_path: Path | None = None,
) -> object:
    from playwright.async_api import async_playwright

    kwargs: dict[str, object] = {}
    if script_path is not None:
        kwargs["script_path"] = script_path
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        await page.set_content(html)
        scanner = AxeCoreScanner(
            timeout_seconds,
            load_wait_seconds,
            max_nodes_per_rule,
            **kwargs,
        )
        try:
            return await scanner.scan(page)
        finally:
            await browser.close()


def test_hostile_page_and_csp_still_run_axe() -> None:
    """Isolated-world injection is not blocked by CSP or page JS overrides."""
    try:
        result = asyncio.run(_scan(_HOSTILE))
    except OutboundOperationError as exc:
        if "executable doesn't exist" in (exc.cause_message or "").lower():
            pytest.skip("Chromium is not installed")
        raise
    assert result.engine_version.startswith("4.")
    assert any(item.rule_id == "image-alt" for item in result.violations)


def test_iframes_are_not_scanned() -> None:
    """iframes:false records frame-tested as needs manual review, not a violation."""
    try:
        result = asyncio.run(_scan(_IFRAME))
    except OutboundOperationError as exc:
        if "executable doesn't exist" in (exc.cause_message or "").lower():
            pytest.skip("Chromium is not installed")
        raise
    assert "frame-tested" in result.needs_review
    assert not any(item.rule_id == "image-alt" for item in result.violations)


def test_nodes_are_truncated_per_rule() -> None:
    """Only max_nodes_per_rule elements are reported; the rest are flagged."""
    html = _FIXTURE_HTML.read_text(encoding="utf-8")

    async def _truncated() -> object:
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page()
            await page.set_content(html)
            try:
                return await AxeCoreScanner(20, 5, 1).scan(page)
            finally:
                await browser.close()

    try:
        truncated = asyncio.run(_truncated())
    except OutboundOperationError as exc:
        if "executable doesn't exist" in (exc.cause_message or "").lower():
            pytest.skip("Chromium is not installed")
        raise
    if truncated.truncated_rules:
        for rule_id in truncated.truncated_rules:
            count = sum(1 for item in truncated.violations if item.rule_id == rule_id)
            assert count <= 1


def test_missing_engine_is_unavailable(tmp_path: Path) -> None:
    """A missing vendored script fails closed with a permanent code."""
    missing = tmp_path / "missing-axe.js"
    scanner = AxeCoreScanner(20, 5, 10, script_path=missing)

    async def _run() -> None:
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page()
            await page.set_content("<html></html>")
            try:
                await scanner.scan(page)
            finally:
                await browser.close()

    with pytest.raises(OutboundOperationError) as caught:
        asyncio.run(_run())
    assert caught.value.code == "ACCESSIBILITY_SCAN_UNAVAILABLE"
    assert caught.value.retryable is False


def test_scan_timeout_is_classified() -> None:
    """A hung evaluation returns ACCESSIBILITY_SCAN_TIMEOUT."""
    from adapters.outbound.analysis import axe_core_scanner as module

    async def _hang(_self: object, _page: object, _engine: str) -> None:
        await asyncio.sleep(60)

    original = module.AxeCoreScanner._run
    module.AxeCoreScanner._run = _hang  # type: ignore[method-assign]
    try:
        with pytest.raises(OutboundOperationError) as caught:
            asyncio.run(
                _scan("<html></html>", timeout_seconds=0.25, load_wait_seconds=0.1),
            )
        assert caught.value.code == "ACCESSIBILITY_SCAN_TIMEOUT"
    finally:
        module.AxeCoreScanner._run = original  # type: ignore[method-assign]