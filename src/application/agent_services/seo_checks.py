"""Deterministic SEO signal checks against a DOM snapshot."""

from __future__ import annotations

import json
import re
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from application.agents.contracts import PageEvidenceRef
from application.agents.finding_factory import make_finding
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import EvidenceKind, Severity
from ports.outbound.results import AccessibilityAuditResult


_IMPACT_PREFIX = "Impact: "
_FIX_PREFIX = " Fix: "

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_CANONICAL_RE = re.compile(
    r"""<link[^>]+rel=["']canonical["'][^>]*>""",
    re.IGNORECASE,
)
_META_TAG_RE = re.compile(r"<meta\s+([^>]+)>", re.IGNORECASE)
_ATTR_RE = re.compile(
    r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(['"])(.*?)\2""",
)
_HEADING_RE = re.compile(r"<h([1-6])\b", re.IGNORECASE)
_IMG_TAG_RE = re.compile(r"<img\b([^>]*)>", re.IGNORECASE)
_JSON_LD_RE = re.compile(
    r"""<script[^>]+type=["']application/ld\+json["'][^>]*>(.*?)</script>""",
    re.IGNORECASE | re.DOTALL,
)
_ITEMSCOPE_RE = re.compile(r"\bitemscope\b", re.IGNORECASE)

_OG_CORE = ("og:title", "og:description", "og:url")
_TWITTER_CARD = "twitter:card"


def collect_seo_findings(
    page_url: str,
    evidence: PageEvidenceRef,
) -> Tuple[Finding, ...]:
    """Return evidence-backed SEO findings for one page snapshot."""
    html = evidence.dom_summary
    audit = evidence.accessibility
    builders: Sequence[Callable[[], Optional[Finding]]] = (
        lambda: _missing_title(page_url, html),
        lambda: _missing_canonical(page_url, html),
        lambda: _meta_description(page_url, html),
        lambda: _heading_outline(page_url, html),
        lambda: _open_graph(page_url, html),
        lambda: _twitter_card(page_url, html),
        lambda: _robots_noindex(page_url, html),
        lambda: _image_alt_seo(page_url, html, audit),
        lambda: _structured_data(page_url, html),
    )
    findings: List[Finding] = []
    for build in builders:
        finding = build()
        if finding is not None:
            findings.append(finding)
    return tuple(findings)


def _describe(impact: str, fix: str) -> str:
    return f"{_IMPACT_PREFIX}{impact.rstrip('.')}.{_FIX_PREFIX}{fix.rstrip('.')}."


def _meta_content(html: str, *, name: str = "", prop: str = "") -> Optional[str]:
    """Return trimmed meta content for the first matching name or property."""
    target = name.lower() if name else prop.lower()
    key = "name" if name else "property"
    for match in _META_TAG_RE.finditer(html):
        attrs = {k.lower(): v for k, v in _parse_attrs(match.group(1))}
        if attrs.get(key, "").lower() != target:
            continue
        return attrs.get("content", "").strip()
    return None


def _parse_attrs(fragment: str) -> Iterable[Tuple[str, str]]:
    for match in _ATTR_RE.finditer(fragment):
        yield match.group(1), match.group(3)


def _robots_tokens(html: str) -> Tuple[str, ...]:
    tokens: List[str] = []
    for key in ("robots", "googlebot"):
        raw = _meta_content(html, name=key)
        if raw:
            tokens.extend(part.strip().lower() for part in raw.split(","))
    return tuple(tokens)


def _accessibility_has_rule(
    audit: Optional[AccessibilityAuditResult],
    rule_id: str,
) -> bool:
    if audit is None or audit.failure_code:
        return False
    return any(item.rule_id == rule_id for item in audit.violations)


def _missing_title(page_url: str, html: str) -> Optional[Finding]:
    match = _TITLE_RE.search(html)
    if match and match.group(1).strip():
        return None
    return make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Missing document title",
        description=_describe(
            "Browsers and search engines rely on the title for tabs and result links",
            "Add a unique `<title>` in `<head>` that names this page",
        ),
        page_url=page_url,
        summary="No non-empty <title> element was found in the DOM snapshot.",
        kind=EvidenceKind.DOM,
        signal="missing_title",
        location="title",
    )


def _missing_canonical(page_url: str, html: str) -> Optional[Finding]:
    if _CANONICAL_RE.search(html):
        return None
    return make_finding(
        category="seo",
        severity=Severity.MEDIUM,
        title="Missing canonical link",
        description=_describe(
            "Duplicate URLs can split signals when no canonical is declared",
            'Add `<link rel="canonical" href="…">` pointing at the preferred URL',
        ),
        page_url=page_url,
        summary="No rel=canonical link was found in the DOM snapshot.",
        kind=EvidenceKind.DOM,
        signal="missing_canonical",
        location='link[rel="canonical"]',
    )


def _meta_description(page_url: str, html: str) -> Optional[Finding]:
    content = _meta_content(html, name="description")
    if content:
        return None
    return make_finding(
        category="seo",
        severity=Severity.MEDIUM,
        title="Missing meta description",
        description=_describe(
            "Search engines may compose snippets from other on-page text",
            'Add `<meta name="description" content="…">` with a concise summary (~50–160 characters)',
        ),
        page_url=page_url,
        summary='meta[name="description"] is missing or empty.',
        kind=EvidenceKind.DOM,
        signal="missing_meta_description",
        location='meta[name="description"]',
    )


def _heading_outline(page_url: str, html: str) -> Optional[Finding]:
    """Flag skipped heading levels; h1 count is owned by the HTML document agent."""
    levels = [int(match.group(1)) for match in _HEADING_RE.finditer(html)]
    if len(levels) < 2:
        return None
    previous = levels[0]
    for level in levels[1:]:
        if level > previous + 1:
            return make_finding(
                category="seo",
                severity=Severity.LOW,
                title="Skipped heading level",
                description=_describe(
                    "Jumping heading levels can confuse outline-based parsers",
                    f"Insert the missing h{previous + 1} (or renumber) so levels do not skip",
                ),
                page_url=page_url,
                summary=(
                    f"heading_levels={levels}; jumped from h{previous} to h{level}."
                ),
                kind=EvidenceKind.DOM,
                signal="skipped_heading_level",
                location=f"h{level}",
            )
        previous = level
    return None


def _open_graph(page_url: str, html: str) -> Optional[Finding]:
    missing = [tag for tag in _OG_CORE if not _meta_content(html, prop=tag)]
    if not missing:
        return None
    return make_finding(
        category="seo",
        severity=Severity.MEDIUM,
        title="Incomplete Open Graph tags",
        description=_describe(
            "Link previews on social platforms may omit title, summary, or URL",
            f"Add Open Graph `<meta property=\"…\" content=\"…\">` for: {', '.join(missing)}",
        ),
        page_url=page_url,
        summary=f"missing_og={','.join(missing)}",
        kind=EvidenceKind.DOM,
        signal="incomplete_open_graph",
        location="meta[property^='og:']",
    )


def _twitter_card(page_url: str, html: str) -> Optional[Finding]:
    if not any(_meta_content(html, prop=tag) for tag in _OG_CORE):
        return None
    if _meta_content(html, prop=_TWITTER_CARD) or _meta_content(
        html,
        name=_TWITTER_CARD,
    ):
        return None
    return make_finding(
        category="seo",
        severity=Severity.LOW,
        title="Missing Twitter card metadata",
        description=_describe(
            "Twitter/X may fall back to generic previews without card tags",
            'Add `<meta name="twitter:card" content="summary_large_image">` plus title/description as needed',
        ),
        page_url=page_url,
        summary="og: tags exist but twitter:card is missing.",
        kind=EvidenceKind.DOM,
        signal="missing_twitter_card",
        location='meta[name="twitter:card"]',
    )


def _robots_noindex(page_url: str, html: str) -> Optional[Finding]:
    if "noindex" not in _robots_tokens(html):
        return None
    return make_finding(
        category="seo",
        severity=Severity.HIGH,
        title="Page blocks indexing",
        description=_describe(
            "noindex tells search engines not to include this URL in results",
            "Remove noindex from meta robots (or HTTP headers) when the page should be discoverable",
        ),
        page_url=page_url,
        summary='meta robots/googlebot includes "noindex".',
        kind=EvidenceKind.DOM,
        signal="noindex_meta",
        location='meta[name="robots"]',
    )


def _image_alt_seo(
    page_url: str,
    html: str,
    audit: Optional[AccessibilityAuditResult],
) -> Optional[Finding]:
    if _accessibility_has_rule(audit, "image-alt"):
        return None
    missing = 0
    for attrs_match in _IMG_TAG_RE.finditer(html):
        attrs = {k.lower(): v for k, v in _parse_attrs(attrs_match.group(1))}
        if "alt" not in attrs:
            missing += 1
    if missing == 0:
        return None
    return make_finding(
        category="seo",
        severity=Severity.LOW,
        title="Images missing alt text (SEO)",
        description=_describe(
            "Image search and rich results use alt text to interpret non-text content",
            f"Add descriptive `alt` on {missing} image(s), or `alt=\"\"` only for purely decorative images",
        ),
        page_url=page_url,
        summary=f"images_missing_alt={missing}",
        kind=EvidenceKind.DOM,
        signal="images_missing_alt_seo",
        location="img[alt]",
    )


def _structured_data(page_url: str, html: str) -> Optional[Finding]:
    if _ITEMSCOPE_RE.search(html):
        return None
    for match in _JSON_LD_RE.finditer(html):
        payload = match.group(1).strip()
        if not payload:
            continue
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if parsed:
            return None
    return make_finding(
        category="seo",
        severity=Severity.LOW,
        title="No structured data detected",
        description=_describe(
            "Structured data helps search engines understand entities on the page",
            "Add JSON-LD (`<script type=\"application/ld+json\">`) or microdata for the main entity",
        ),
        page_url=page_url,
        summary="No valid JSON-LD block or itemscope markup found.",
        kind=EvidenceKind.DOM,
        signal="missing_structured_data",
        location='script[type="application/ld+json"]',
    )