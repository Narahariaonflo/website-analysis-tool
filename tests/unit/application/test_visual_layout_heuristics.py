"""Unit tests for deterministic visual and mobile layout heuristics."""

from application.agent_services.visual_layout_heuristic_checks import (
    collect_visual_layout_findings,
)
from application.agents.contracts import PageEvidenceRef
from application.evidence.layout_metrics_snapshot import LayoutMetricsSnapshot


def _metrics(
    *,
    profile: str = "mobile",
    overflow: int = 0,
    small: int = 0,
    clipped: int = 0,
    empty_ratio: float = 0.0,
) -> LayoutMetricsSnapshot:
    summary = (
        f"profile={profile}; horizontal_overflow_px={overflow}; "
        f"small_text_nodes={small}; clipped_text_nodes={clipped}"
    )
    return LayoutMetricsSnapshot(
        device_profile=profile,
        viewport_width=390 if profile == "mobile" else 1280,
        viewport_height=844 if profile == "mobile" else 720,
        horizontal_overflow_px=overflow,
        small_text_count=small,
        clipped_text_count=clipped,
        large_empty_region_ratio=empty_ratio,
        evidence_summary=summary,
    )


def test_mobile_overflow_emits_layout_finding() -> None:
    evidence = PageEvidenceRef(
        page_url="https://example.com/",
        dom_summary="<html></html>",
        layout_metrics=_metrics(profile="mobile", overflow=200),
        companion_layout_metrics=_metrics(profile="desktop", overflow=0),
        screenshot_ref="artifacts/mobile.png",
    )
    findings = collect_visual_layout_findings("https://example.com/", evidence)
    titles = {item.title for item in findings}
    assert "Horizontal viewport overflow detected" in titles
    assert "Mobile vs desktop layout mismatch" in titles
    overflow = next(
        item
        for item in findings
        if "horizontal_viewport_overflow" in item.fingerprint
    )
    assert overflow.category == "layout"
    assert "Heuristic judgement" in overflow.description
    assert overflow.evidence[0].artifact_ref == "artifacts/mobile.png"


def test_ok_mobile_layout_stays_quiet() -> None:
    evidence = PageEvidenceRef(
        page_url="https://example.com/",
        dom_summary="<html></html>",
        layout_metrics=_metrics(profile="mobile", overflow=0, small=0, clipped=0),
        companion_layout_metrics=_metrics(profile="desktop", overflow=0),
    )
    assert collect_visual_layout_findings("https://example.com/", evidence) == ()


def test_missing_layout_metrics_skips_checks() -> None:
    evidence = PageEvidenceRef(
        page_url="https://example.com/",
        dom_summary="<html></html>",
    )
    assert collect_visual_layout_findings("https://example.com/", evidence) == ()