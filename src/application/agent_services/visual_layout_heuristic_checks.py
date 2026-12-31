"""Deterministic visual and mobile layout heuristics from capture metrics."""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from application.agents.contracts import PageEvidenceRef
from application.agents.finding_factory import make_heuristic_finding
from application.evidence.layout_metrics_snapshot import LayoutMetricsSnapshot
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import EvidenceKind, Severity

_OVERFLOW_THRESHOLD_PX = 8
_SMALL_TEXT_THRESHOLD = 3
_CLIPPED_TEXT_THRESHOLD = 2
_EMPTY_REGION_RATIO = 0.5
_COMPANION_OVERFLOW_DELTA = 40


def collect_visual_layout_findings(
    page_url: str,
    evidence: PageEvidenceRef,
) -> Tuple[Finding, ...]:
    """Return layout heuristic observations for one page capture."""
    findings: List[Finding] = []
    primary = evidence.layout_metrics
    companion = evidence.companion_layout_metrics
    screenshot_ref = evidence.screenshot_ref
    companion_shot = evidence.companion_screenshot_ref

    if primary is None:
        return ()

    if primary.horizontal_overflow_px >= _OVERFLOW_THRESHOLD_PX:
        findings.append(
            _overflow_finding(
                page_url,
                primary,
                screenshot_ref,
                profile_label=primary.device_profile,
            ),
        )

    if primary.small_text_count >= _SMALL_TEXT_THRESHOLD:
        findings.append(
            _small_text_finding(page_url, primary, screenshot_ref),
        )

    if primary.clipped_text_count >= _CLIPPED_TEXT_THRESHOLD:
        findings.append(
            _clipped_text_finding(page_url, primary, screenshot_ref),
        )

    if primary.large_empty_region_ratio >= _EMPTY_REGION_RATIO:
        findings.append(
            _empty_region_finding(page_url, primary, screenshot_ref),
        )

    if primary.device_profile == "mobile" and companion is not None:
        mismatch = _companion_layout_mismatch(primary, companion)
        if mismatch is not None:
            findings.append(
                _responsive_mismatch_finding(
                    page_url,
                    mismatch,
                    primary,
                    companion,
                    screenshot_ref,
                    companion_shot,
                ),
            )

    return tuple(findings)


def _overflow_finding(
    page_url: str,
    metrics: LayoutMetricsSnapshot,
    screenshot_ref: Optional[str],
    *,
    profile_label: str,
) -> Finding:
    return make_heuristic_finding(
        category="layout",
        severity=Severity.HIGH if profile_label == "mobile" else Severity.MEDIUM,
        title="Horizontal viewport overflow detected",
        observation=(
            f"Measured content width exceeds the {profile_label} viewport by "
            f"{metrics.horizontal_overflow_px}px based on scrollWidth vs innerWidth"
        ),
        recommendation=(
            "Use responsive CSS (max-width: 100%, flex/grid wrap, or overflow-x) "
            "so content fits narrow viewports without sideways scrolling"
        ),
        page_url=page_url,
        summary=metrics.evidence_summary,
        signal="horizontal_viewport_overflow",
        confidence=0.85,
        location="document",
        evidence_kind=EvidenceKind.SCREENSHOT if screenshot_ref else EvidenceKind.DOM,
        artifact_ref=screenshot_ref,
    )


def _small_text_finding(
    page_url: str,
    metrics: LayoutMetricsSnapshot,
    screenshot_ref: Optional[str],
) -> Finding:
    return make_heuristic_finding(
        category="layout",
        severity=Severity.MEDIUM,
        title="Very small text detected",
        observation=(
            f"Found {metrics.small_text_count} text nodes rendered below 10px "
            "in the captured viewport"
        ),
        recommendation=(
            "Increase base font sizes on mobile and avoid sub-10px copy for "
            "body or control labels"
        ),
        page_url=page_url,
        summary=metrics.evidence_summary,
        signal="extremely_small_text",
        confidence=0.8,
        location="body",
        evidence_kind=EvidenceKind.SCREENSHOT if screenshot_ref else EvidenceKind.DOM,
        artifact_ref=screenshot_ref,
    )


def _clipped_text_finding(
    page_url: str,
    metrics: LayoutMetricsSnapshot,
    screenshot_ref: Optional[str],
) -> Finding:
    return make_heuristic_finding(
        category="layout",
        severity=Severity.MEDIUM,
        title="Text may be clipped or truncated",
        observation=(
            f"Found {metrics.clipped_text_count} elements with hidden overflow "
            "where scrollHeight exceeds visible client height"
        ),
        recommendation=(
            "Allow wrapping or expand containers so important copy is not cut "
            "off on the captured viewport"
        ),
        page_url=page_url,
        summary=metrics.evidence_summary,
        signal="clipped_text",
        confidence=0.78,
        location="body",
        evidence_kind=EvidenceKind.SCREENSHOT if screenshot_ref else EvidenceKind.DOM,
        artifact_ref=screenshot_ref,
    )


def _empty_region_finding(
    page_url: str,
    metrics: LayoutMetricsSnapshot,
    screenshot_ref: Optional[str],
) -> Finding:
    return make_heuristic_finding(
        category="layout",
        severity=Severity.LOW,
        title="Large empty viewport regions",
        observation=(
            "Multiple vertical bands in the viewport contain little or no "
            f"visible text (empty_band_ratio={metrics.large_empty_region_ratio:.2f})"
        ),
        recommendation=(
            "Reduce excessive vertical padding or fold sparse sections so "
            "mobile users see meaningful content without long blank gaps"
        ),
        page_url=page_url,
        summary=metrics.evidence_summary,
        signal="large_empty_regions",
        confidence=0.7,
        location="viewport",
        evidence_kind=EvidenceKind.SCREENSHOT if screenshot_ref else EvidenceKind.DOM,
        artifact_ref=screenshot_ref,
    )


def _companion_layout_mismatch(
    primary: LayoutMetricsSnapshot,
    companion: LayoutMetricsSnapshot,
) -> Optional[Tuple[str, int, int]]:
    if primary.device_profile != "mobile":
        return None
    if primary.horizontal_overflow_px >= _OVERFLOW_THRESHOLD_PX and (
        companion.horizontal_overflow_px < _OVERFLOW_THRESHOLD_PX
    ):
        return (
            "mobile_capture_overflows_desktop_does_not",
            primary.horizontal_overflow_px,
            companion.horizontal_overflow_px,
        )
    delta_overflow = primary.horizontal_overflow_px - companion.horizontal_overflow_px
    if delta_overflow >= _COMPANION_OVERFLOW_DELTA:
        return (
            "mobile_overflow_exceeds_desktop",
            primary.horizontal_overflow_px,
            companion.horizontal_overflow_px,
        )
    clip_delta = primary.clipped_text_count - companion.clipped_text_count
    if clip_delta >= 2:
        return (
            "mobile_more_clipped_text_than_desktop",
            primary.clipped_text_count,
            companion.clipped_text_count,
        )
    return None


def _responsive_mismatch_finding(
    page_url: str,
    mismatch: Sequence[object],
    primary: LayoutMetricsSnapshot,
    companion: LayoutMetricsSnapshot,
    screenshot_ref: Optional[str],
    companion_shot: Optional[str],
) -> Finding:
    code = str(mismatch[0])
    observation_map = {
        "mobile_capture_overflows_desktop_does_not": (
            "Mobile capture shows horizontal overflow while the desktop "
            "viewport pass in the same session does not"
        ),
        "mobile_overflow_exceeds_desktop": (
            "Mobile horizontal overflow is substantially worse than desktop "
            "in the same browsing session"
        ),
        "mobile_more_clipped_text_than_desktop": (
            "More clipped text nodes were measured on mobile than on desktop "
            "for the same URL"
        ),
    }
    observation = observation_map.get(
        code,
        "Mobile and desktop layout metrics differ materially in the same session",
    )
    artifact = screenshot_ref or companion_shot
    summary = f"{primary.evidence_summary}; companion={companion.evidence_summary}; code={code}"
    return make_heuristic_finding(
        category="layout",
        severity=Severity.HIGH,
        title="Mobile vs desktop layout mismatch",
        observation=(
            f"{observation}. This is a measured layout delta, not a visual "
            "design review"
        ),
        recommendation=(
            "Test breakpoints between 390px and desktop widths; fix overflow "
            "and truncation that appear only on narrow viewports"
        ),
        page_url=page_url,
        summary=summary,
        signal=f"layout_mismatch:{code}",
        confidence=0.82,
        location="viewport",
        evidence_kind=EvidenceKind.SCREENSHOT if artifact else EvidenceKind.DOM,
        artifact_ref=artifact,
    )