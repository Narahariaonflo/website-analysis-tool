"""Trust and conversion heuristic checks (DOM + link evidence)."""

from __future__ import annotations

import re
from typing import Optional, Sequence

from application.agent_services.heuristic_dom_parsing import (
    COMPANY_PATH_RE,
    CONTACT_HREF_RE,
    CTA_RE,
    POLICY_PATH_RE,
    PROOF_PATH_RE,
    any_pattern,
    cta_candidates,
    iter_inputs,
    labeled_input_ids,
    link_hrefs,
)
from application.agents.finding_factory import make_heuristic_finding
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import Severity


def trust_and_conversion_findings(
    page_url: str,
    html: str,
    links: Sequence[str],
) -> tuple[Finding, ...]:
    """Build trust/conversion heuristic findings for one page."""
    builders = (
        lambda: _no_observable_contact_methods(page_url, html, links),
        lambda: _no_policy_links(page_url, links),
        lambda: _no_company_info_links(page_url, links),
        lambda: _no_social_proof_links(page_url, links),
        lambda: _missing_clear_cta(page_url, html),
        lambda: _form_inputs_without_labels(page_url, html),
        lambda: _contact_path_hard_to_find(page_url, html, links),
    )
    findings: list[Finding] = []
    for build in builders:
        finding = build()
        if finding is not None:
            findings.append(finding)
    return tuple(findings)


def _no_observable_contact_methods(
    page_url: str,
    html: str,
    links: Sequence[str],
) -> Optional[Finding]:
    if CONTACT_HREF_RE.search(" ".join(links)) or CONTACT_HREF_RE.search(html):
        return None
    return make_heuristic_finding(
        category="trust",
        severity=Severity.INFO,
        title="No observable contact methods",
        observation=(
            "This snapshot does not show mailto, tel, or an obvious contact path "
            "(absence is missing evidence, not a trustworthiness claim)"
        ),
        recommendation=(
            "Add verifiable contact methods visitors can use without guessing"
        ),
        page_url=page_url,
        summary="trust_contact_methods=not_observed",
        signal="no_contact_methods",
        confidence=0.7,
        location="a[href]",
    )


def _no_policy_links(page_url: str, links: Sequence[str]) -> Optional[Finding]:
    if any_pattern(links, POLICY_PATH_RE):
        return None
    return make_heuristic_finding(
        category="trust",
        severity=Severity.INFO,
        title="No privacy or policy links observed",
        observation=(
            "No links mentioning privacy, terms, cookies, or legal pages appear "
            "in collected link evidence for this page"
        ),
        recommendation=(
            "Link to privacy and terms pages from the footer when they exist on the site"
        ),
        page_url=page_url,
        summary="policy_links=not_observed",
        signal="no_policy_links",
        confidence=0.68,
        location="a[href]",
    )


def _no_company_info_links(page_url: str, links: Sequence[str]) -> Optional[Finding]:
    if any_pattern(links, COMPANY_PATH_RE):
        return None
    return make_heuristic_finding(
        category="trust",
        severity=Severity.INFO,
        title="No company information links observed",
        observation=(
            "No about, company, or team links were found in the snapshot link set"
        ),
        recommendation=(
            "Link to an about or company page when organizational context helps visitors"
        ),
        page_url=page_url,
        summary="company_info_links=not_observed",
        signal="no_company_info_links",
        confidence=0.65,
        location="a[href]",
    )


def _no_social_proof_links(page_url: str, links: Sequence[str]) -> Optional[Finding]:
    if any_pattern(links, PROOF_PATH_RE):
        return None
    return make_heuristic_finding(
        category="trust",
        severity=Severity.INFO,
        title="No testimonials or case-study links observed",
        observation=(
            "No testimonial, customer story, review, or case-study links appear "
            "in collected evidence"
        ),
        recommendation=(
            "Link to customer stories or case studies when available to support claims"
        ),
        page_url=page_url,
        summary="social_proof_links=not_observed",
        signal="no_social_proof_links",
        confidence=0.6,
        location="a[href]",
    )


def _missing_clear_cta(page_url: str, html: str) -> Optional[Finding]:
    if CTA_RE.search(cta_candidates(html)):
        return None
    return make_heuristic_finding(
        category="conversion",
        severity=Severity.MEDIUM,
        title="Missing or unclear call to action",
        observation=(
            "No button or link text matched common primary-action phrases in "
            "the DOM snapshot"
        ),
        recommendation=(
            "Add one visible primary CTA (e.g. contact, sign up, get started) above the fold"
        ),
        page_url=page_url,
        summary="cta_phrases=none_matched",
        signal="missing_cta",
        confidence=0.7,
        location="a,button",
    )


def _form_inputs_without_labels(page_url: str, html: str) -> Optional[Finding]:
    labeled = labeled_input_ids(html)
    unlabeled = 0
    for attrs in iter_inputs(html):
        input_type = attrs.get("type", "text").lower()
        if input_type in {"hidden", "submit", "button", "image", "reset"}:
            continue
        if attrs.get("aria-label", "").strip() or attrs.get("aria-labelledby", "").strip():
            continue
        control_id = attrs.get("id", "").strip()
        if control_id and control_id in labeled:
            continue
        unlabeled += 1
    if unlabeled == 0:
        return None
    return make_heuristic_finding(
        category="conversion",
        severity=Severity.MEDIUM,
        title="Form inputs without labels",
        observation=(
            f"{unlabeled} visible input(s) lack an associated label or aria-label "
            "in the DOM snapshot"
        ),
        recommendation=(
            "Pair each input with a <label for=\"…\"> or aria-label so users know what to enter"
        ),
        page_url=page_url,
        summary=f"unlabeled_inputs={unlabeled}",
        signal="form_inputs_without_labels",
        confidence=0.85,
        location="input,label",
    )


def _contact_path_hard_to_find(
    page_url: str,
    html: str,
    links: Sequence[str],
) -> Optional[Finding]:
    hrefs = link_hrefs(html)
    nav_blob = " ".join(list(hrefs[:20]) + list(links)[:20])
    if CONTACT_HREF_RE.search(nav_blob):
        return None
    if CTA_RE.search(html):
        return None
    return make_heuristic_finding(
        category="conversion",
        severity=Severity.LOW,
        title="Contact path is hard to find",
        observation=(
            "Primary links in the snapshot do not include contact, mailto, tel, "
            "or a matched CTA phrase"
        ),
        recommendation=(
            "Place contact or a primary CTA in the header navigation or hero section"
        ),
        page_url=page_url,
        summary="contact_path=prominence_low",
        signal="contact_path_obscure",
        confidence=0.68,
        location="nav,a[href]",
    )