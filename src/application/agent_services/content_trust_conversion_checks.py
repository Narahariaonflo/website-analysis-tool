"""Deterministic content, trust, and conversion heuristics from DOM evidence."""

from __future__ import annotations

import re
from collections import Counter
from typing import List, Optional, Sequence, Tuple

from application.agent_services.heuristic_dom_parsing import (
    CONTACT_HREF_RE,
    GENERIC_H1,
    all_link_targets,
    h1_text,
    visible_text,
)
from application.agent_services.trust_conversion_heuristic_checks import (
    trust_and_conversion_findings,
)
from application.agents.contracts import PageEvidenceRef
from application.agents.finding_factory import make_heuristic_finding
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import Severity


def collect_content_trust_conversion_findings(
    page_url: str,
    evidence: PageEvidenceRef,
) -> Tuple[Finding, ...]:
    """Return heuristic observations for one page snapshot."""
    html = evidence.dom_summary
    links = all_link_targets(html, evidence.discovered_links)
    findings: List[Finding] = []
    for builder in (
        lambda: _weak_value_proposition(page_url, html),
        lambda: _repeated_boilerplate(page_url, html),
        lambda: _missing_contact_on_page(page_url, html, links),
    ):
        finding = builder()
        if finding is not None:
            findings.append(finding)
    findings.extend(trust_and_conversion_findings(page_url, html, links))
    return tuple(findings)


def _weak_value_proposition(page_url: str, html: str) -> Optional[Finding]:
    headline = h1_text(html)
    body_text = visible_text(html)
    if headline and headline.lower() not in GENERIC_H1 and len(headline) >= 12:
        return None
    return make_heuristic_finding(
        category="content",
        severity=Severity.MEDIUM,
        title="Unclear or missing value proposition signals",
        observation=(
            "The visible headline and main copy do not clearly state who this page "
            "is for or what it offers based on the DOM snapshot"
        ),
        recommendation=(
            "Add a specific h1 and supporting copy that name the audience and outcome"
        ),
        page_url=page_url,
        summary=f"h1_text={headline[:80]!r}; visible_text_chars={len(body_text)}",
        signal="weak_value_proposition",
        confidence=0.72,
        location="h1,main",
    )


def _repeated_boilerplate(page_url: str, html: str) -> Optional[Finding]:
    chunks = [
        part.strip()
        for part in re.split(r"</p>|</div>|</li>", html, flags=re.IGNORECASE)
        if part.strip()
    ]
    normalized = [
        visible_text(part).lower()
        for part in chunks
        if len(visible_text(part)) >= 48
    ]
    if not normalized:
        return None
    counts = Counter(normalized)
    repeated, times = counts.most_common(1)[0]
    if times < 2:
        return None
    return make_heuristic_finding(
        category="content",
        severity=Severity.LOW,
        title="Repeated boilerplate copy",
        observation=(
            f"The same text block appears {times} times in the page snapshot"
        ),
        recommendation=(
            "Deduplicate shared footer or placeholder paragraphs or vary copy per section"
        ),
        page_url=page_url,
        summary=f"repeated_block_chars={len(repeated)}; occurrences={times}",
        signal="repeated_boilerplate",
        confidence=0.8,
        location="body",
    )


def _missing_contact_on_page(
    page_url: str,
    html: str,
    links: Sequence[str],
) -> Optional[Finding]:
    blob = " ".join(links) + " " + html
    if CONTACT_HREF_RE.search(blob) or re.search(
        r"\bcontact\b",
        blob,
        re.IGNORECASE,
    ):
        return None
    return make_heuristic_finding(
        category="content",
        severity=Severity.MEDIUM,
        title="Missing contact information signals",
        observation=(
            "No mailto:, tel:, or contact link/text was found in the page evidence"
        ),
        recommendation=(
            "Surface email, phone, or a contact page link in the header or footer"
        ),
        page_url=page_url,
        summary="contact_signals=none_observed",
        signal="missing_contact_signals",
        confidence=0.78,
        location="a[href],footer",
    )