"""Canonical audit report sections and agent category mapping."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, Tuple

SECTION_VISUAL_UX = "visual_ux"
SECTION_CONTENT = "content"
SECTION_TRUST = "trust"
SECTION_CONVERSION = "conversion"
SECTION_SEO = "seo"
SECTION_ACCESSIBILITY = "accessibility"
SECTION_PERFORMANCE = "performance"
SECTION_SECURITY = "security"
_PRIVACY_TITLE_HINTS = ("privacy", "policy", "cookie", "gdpr", "terms", "legal")

AUDIT_SECTION_ORDER: Tuple[str, ...] = (
    SECTION_VISUAL_UX,
    SECTION_CONTENT,
    SECTION_TRUST,
    SECTION_CONVERSION,
    SECTION_SEO,
    SECTION_ACCESSIBILITY,
    SECTION_PERFORMANCE,
    SECTION_SECURITY,
)

SECTION_TITLES: Dict[str, str] = {
    SECTION_VISUAL_UX: "Visual design & UX",
    SECTION_CONTENT: "Content",
    SECTION_TRUST: "Trust & credibility",
    SECTION_CONVERSION: "Conversion & calls to action",
    SECTION_SEO: "SEO & discoverability",
    SECTION_ACCESSIBILITY: "Accessibility",
    SECTION_PERFORMANCE: "Performance & speed",
    SECTION_SECURITY: "Security & privacy",
}

_CATEGORY_TO_SECTION: Dict[str, str] = {
    "layout": SECTION_VISUAL_UX,
    "content": SECTION_CONTENT,
    "trust": SECTION_TRUST,
    "conversion": SECTION_CONVERSION,
    "seo": SECTION_SEO,
    "accessibility": SECTION_ACCESSIBILITY,
    "performance": SECTION_PERFORMANCE,
    "latency": SECTION_PERFORMANCE,
    "security": SECTION_SECURITY,
}

_OTHER_AGENT_CATEGORIES: FrozenSet[str] = frozenset(
    {"broken_link", "console", "html", "heuristics"},
)


@dataclass(frozen=True)
class CategoryMeasurementHint:
    """Optional signal that a section was exercised without findings."""

    section_id: str
    measured: bool
    note: str = ""


def section_for_category(category: str) -> str | None:
    """Map an agent finding category to a report section id."""
    if category in _CATEGORY_TO_SECTION:
        return _CATEGORY_TO_SECTION[category]
    if category in _OTHER_AGENT_CATEGORIES:
        return None
    return None


def section_for_finding(finding) -> str | None:
    """Map a finding to a report section, including privacy-related trust issues."""
    if finding.category == "security":
        return SECTION_SECURITY
    if finding.category == "trust" and _is_privacy_related(finding):
        return SECTION_SECURITY
    return section_for_category(finding.category)


def _is_privacy_related(finding) -> bool:
    """Detect privacy or policy heuristic findings without inventing categories."""
    haystack = f"{finding.title} {finding.description}".lower()
    return any(marker in haystack for marker in _PRIVACY_TITLE_HINTS)


def performance_was_measured(scan_coverage: dict) -> CategoryMeasurementHint:
    """Lighthouse sampling counts as performance measurement without findings."""
    urls = scan_coverage.get("lighthouse_measured_urls") or []
    if urls:
        return CategoryMeasurementHint(
            SECTION_PERFORMANCE,
            True,
            f"Lighthouse sampled {len(urls)} URL(s); no performance findings recorded.",
        )
    return CategoryMeasurementHint(SECTION_PERFORMANCE, False)