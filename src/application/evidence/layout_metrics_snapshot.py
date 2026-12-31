"""Layout measurement snapshots for heuristic layout checks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

from domain.value_objects.enums import DeviceProfile


@dataclass(frozen=True)
class LayoutMetricsSnapshot:
    """Bounded layout measurements for one viewport."""

    device_profile: str
    viewport_width: int
    viewport_height: int
    horizontal_overflow_px: int
    small_text_count: int
    clipped_text_count: int
    large_empty_region_ratio: float
    evidence_summary: str

    @staticmethod
    def from_browser_payload(
        profile: DeviceProfile,
        payload: Mapping[str, Any],
    ) -> "LayoutMetricsSnapshot":
        """Normalize Playwright evaluate output."""
        small = int(payload.get("smallTextCount", 0))
        clipped = int(payload.get("clippedTextCount", 0))
        overflow_px = int(payload.get("horizontalOverflowPx", 0))
        ratio = float(payload.get("largeEmptyRegionRatio", 0.0))
        summary_parts = [
            f"profile={profile.value}",
            f"viewport={payload.get('viewportWidth')}x{payload.get('viewportHeight')}",
            f"horizontal_overflow_px={overflow_px}",
            f"small_text_nodes={small}",
            f"clipped_text_nodes={clipped}",
            f"large_empty_region_ratio={ratio:.2f}",
        ]
        samples = payload.get("smallTextSamples") or []
        if samples:
            first = samples[0]
            summary_parts.append(
                f"small_text_sample={first.get('tag')}@{first.get('fontSizePx')}px",
            )
        return LayoutMetricsSnapshot(
            device_profile=profile.value,
            viewport_width=int(payload.get("viewportWidth", 0)),
            viewport_height=int(payload.get("viewportHeight", 0)),
            horizontal_overflow_px=overflow_px,
            small_text_count=small,
            clipped_text_count=clipped,
            large_empty_region_ratio=ratio,
            evidence_summary="; ".join(summary_parts),
        )


def layout_metrics_to_json(snapshot: LayoutMetricsSnapshot) -> str:
    """Serialize for PageEvidenceRef transport."""
    return json.dumps(
        {
            "device_profile": snapshot.device_profile,
            "viewport_width": snapshot.viewport_width,
            "viewport_height": snapshot.viewport_height,
            "horizontal_overflow_px": snapshot.horizontal_overflow_px,
            "small_text_count": snapshot.small_text_count,
            "clipped_text_count": snapshot.clipped_text_count,
            "large_empty_region_ratio": snapshot.large_empty_region_ratio,
            "evidence_summary": snapshot.evidence_summary,
        },
        separators=(",", ":"),
    )


def layout_metrics_from_json(raw: str) -> LayoutMetricsSnapshot:
    """Deserialize layout metrics from evidence JSON."""
    payload = json.loads(raw)
    profile = DeviceProfile(payload["device_profile"])
    return LayoutMetricsSnapshot.from_browser_payload(
        profile,
        {
            "viewportWidth": payload["viewport_width"],
            "viewportHeight": payload["viewport_height"],
            "horizontalOverflowPx": payload["horizontal_overflow_px"],
            "smallTextCount": payload["small_text_count"],
            "clippedTextCount": payload["clipped_text_count"],
            "largeEmptyRegionRatio": payload["large_empty_region_ratio"],
            "smallTextSamples": [],
        },
    )