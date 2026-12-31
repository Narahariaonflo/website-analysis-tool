"""Run the vendored axe-core engine on a live Chromium page."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from ports.outbound.axe import AxePort
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import AccessibilityAuditResult, AccessibilityViolation


_DIRECTORY = Path(__file__).resolve().parent
VENDORED_AXE_PATH = _DIRECTORY / "vendor" / "axe.min.js"
_COLLECT_PATH = _DIRECTORY / "axe_collect.js"
_RULE_TAGS = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice")
# no-autoplay-audio needs media preloading, which would fetch media from the target.
_DISABLED_RULES = ("no-autoplay-audio",)
_MAX_SNIPPET_CHARS = 200
_MAX_DETAIL_CHARS = 300
_WORLD_NAME = "orca-axe"


class AxeCoreScanner(AxePort):
    """Audit the top document in an isolated world, under one time budget.

    The isolated world shares the DOM but not JavaScript globals, so an
    untrusted page cannot replace axe or forge its results, and the page's
    Content Security Policy does not block the engine.
    """

    def __init__(
        self,
        timeout_seconds: float,
        load_wait_seconds: float,
        max_nodes_per_rule: int,
        script_path: Path = VENDORED_AXE_PATH,
    ) -> None:
        """Store the scan budget, evidence bound, and engine location."""
        self._timeout_seconds = timeout_seconds
        self._load_wait_seconds = load_wait_seconds
        self._max_nodes_per_rule = max_nodes_per_rule
        self._script_path = script_path
        self._source: Optional[str] = None

    async def scan(self, page: Any) -> AccessibilityAuditResult:
        """Return axe results for a Playwright page or raise a classified error."""
        engine = self._engine_source()
        try:
            return await asyncio.wait_for(self._run(page, engine), self._timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise _failure("ACCESSIBILITY_SCAN_TIMEOUT", True, exc) from exc
        except OutboundOperationError:
            raise
        except Exception as exc:
            raise _failure("ACCESSIBILITY_SCAN_FAILED", True, exc) from exc

    def _engine_source(self) -> str:
        """Read the engine once; a missing engine means axe cannot run at all."""
        if self._source is None:
            try:
                self._source = self._script_path.read_text(encoding="utf-8")
            except OSError as exc:
                raise _failure("ACCESSIBILITY_SCAN_UNAVAILABLE", False, exc) from exc
        return self._source

    async def _run(self, page: Any, engine: str) -> AccessibilityAuditResult:
        loaded = await self._wait_for_load(page)
        # The session is released when the capture closes its browser context.
        session = await page.context.new_cdp_session(page)
        tree = await session.send("Page.getFrameTree")
        world = await session.send(
            "Page.createIsolatedWorld",
            {"frameId": tree["frameTree"]["frame"]["id"], "worldName": _WORLD_NAME},
        )
        context_id = world["executionContextId"]
        await self._evaluate(session, context_id, engine)
        options = {
            "tags": _RULE_TAGS,
            "disabledRules": _DISABLED_RULES,
            "maxNodesPerRule": self._max_nodes_per_rule,
            "maxSnippetChars": _MAX_SNIPPET_CHARS,
            "maxDetailChars": _MAX_DETAIL_CHARS,
        }
        collect = _COLLECT_PATH.read_text(encoding="utf-8").strip()
        raw = await self._evaluate(
            session,
            context_id,
            f"({collect})({json.dumps(options)})",
        )
        return _to_result(str(page.url), raw, loaded)

    async def _wait_for_load(self, page: Any) -> bool:
        """Wait briefly for stylesheets and images that contrast and size rules read."""
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError

        try:
            await page.wait_for_load_state(
                "load",
                timeout=self._load_wait_seconds * 1000,
            )
        except PlaywrightTimeoutError:
            return False
        return True

    async def _evaluate(self, session: Any, context_id: int, expression: str) -> Any:
        response = await session.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "contextId": context_id,
                "awaitPromise": True,
                "returnByValue": True,
                "timeout": self._timeout_seconds * 1000,
            },
        )
        details = response.get("exceptionDetails")
        if details:
            thrown = details.get("exception", {}).get("description")
            raise OutboundOperationError(
                "ACCESSIBILITY_SCAN_FAILED",
                True,
                cause_message=str(thrown or details.get("text", ""))[:_MAX_DETAIL_CHARS],
            )
        return response.get("result", {}).get("value")


def _to_result(
    page_url: str,
    raw: Mapping[str, Any],
    page_loaded: bool,
) -> AccessibilityAuditResult:
    """Normalize the page-side payload into one violation per element."""
    violations = []
    truncated = []
    for rule in raw["violations"]:
        if rule["nodeCount"] > len(rule["nodes"]):
            truncated.append(rule["id"])
        violations.extend(_violation(rule, node) for node in rule["nodes"])
    evaluated = [rule["id"] for rule in raw["violations"]]
    for outcome in ("incomplete", "passes", "inapplicable"):
        evaluated.extend(raw[outcome])
    return AccessibilityAuditResult(
        page_url=page_url,
        violations=tuple(violations),
        engine_version=raw["engineVersion"],
        evaluated_rules=tuple(sorted(set(evaluated))),
        needs_review=tuple(sorted(raw["incomplete"])),
        truncated_rules=tuple(sorted(truncated)),
        page_loaded=page_loaded,
    )


def _violation(rule: Dict[str, Any], node: Mapping[str, str]) -> AccessibilityViolation:
    return AccessibilityViolation(
        rule_id=rule["id"],
        impact=str(rule.get("impact") or ""),
        target=node["selector"],
        summary=rule["help"],
        standards=tuple(rule["tags"]),
        html=node["html"],
        detail=node["detail"],
    )


def _failure(code: str, retryable: bool, cause: BaseException) -> OutboundOperationError:
    return OutboundOperationError(
        code,
        retryable,
        cause_type=type(cause).__name__,
        cause_message=str(cause),
        stage="accessibility",
    )
