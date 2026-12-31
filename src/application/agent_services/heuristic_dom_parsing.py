"""DOM parsing helpers for heuristic content/trust/conversion checks."""

from __future__ import annotations

import re
from typing import Iterable, List, Sequence, Tuple

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_LINK_RE = re.compile(
    r"""<a\b([^>]*)>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)
_INPUT_RE = re.compile(r"<input\b([^>]*)>", re.IGNORECASE)
_LABEL_RE = re.compile(r"<label\b([^>]*)>(.*?)</label>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(
    r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(['"])(.*?)\2""",
)
_BUTTON_RE = re.compile(
    r"<button\b([^>]*)>(.*?)</button>",
    re.IGNORECASE | re.DOTALL,
)

CONTACT_HREF_RE = re.compile(r"mailto:|tel:|contact", re.IGNORECASE)
POLICY_PATH_RE = re.compile(
    r"privacy|terms|cookie|legal|gdpr|disclaimer",
    re.IGNORECASE,
)
COMPANY_PATH_RE = re.compile(
    r"about|company|team|who-we|our-story|leadership",
    re.IGNORECASE,
)
PROOF_PATH_RE = re.compile(
    r"testimonial|case-?study|customers?|reviews?|success-stor",
    re.IGNORECASE,
)
CTA_RE = re.compile(
    r"\b("
    r"get started|sign up|signup|register|buy now|shop now|contact us|"
    r"learn more|subscribe|book a demo|request demo|free trial|try free|"
    r"add to cart|download|join now|talk to us|get in touch"
    r")\b",
    re.IGNORECASE,
)
GENERIC_H1 = frozenset(
    {"home", "welcome", "hello", "index", "homepage", "untitled", "page"},
)


def parse_attrs(fragment: str) -> Iterable[Tuple[str, str]]:
    for match in _ATTR_RE.finditer(fragment):
        yield match.group(1), match.group(3)


def visible_text(fragment: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", fragment)).strip()


def h1_text(html: str) -> str:
    match = _H1_RE.search(html)
    return visible_text(match.group(1)) if match else ""


def all_link_targets(html: str, discovered: Tuple[str, ...]) -> Tuple[str, ...]:
    hrefs: List[str] = list(discovered)
    for attrs_match, inner in _LINK_RE.findall(html):
        attrs = {k.lower(): v for k, v in parse_attrs(attrs_match)}
        href = attrs.get("href", "").strip()
        if href:
            hrefs.append(href)
        text = visible_text(inner)
        if text:
            hrefs.append(text)
    return tuple(hrefs)


def link_hrefs(html: str) -> Tuple[str, ...]:
    hrefs: List[str] = []
    for attrs_match, _inner in _LINK_RE.findall(html):
        attrs = {k.lower(): v for k, v in parse_attrs(attrs_match)}
        href = attrs.get("href", "").strip()
        if href:
            hrefs.append(href)
    return tuple(hrefs)


def any_pattern(targets: Sequence[str], pattern: re.Pattern[str]) -> bool:
    return any(pattern.search(item) for item in targets)


def cta_candidates(html: str) -> str:
    candidates: List[str] = []
    for attrs_match, inner in _LINK_RE.findall(html):
        attrs = {k.lower(): v for k, v in parse_attrs(attrs_match)}
        candidates.append(visible_text(inner))
        candidates.append(attrs.get("aria-label", ""))
    for _attrs_match, inner in _BUTTON_RE.findall(html):
        candidates.append(visible_text(inner))
    return " ".join(part for part in candidates if part)


def labeled_input_ids(html: str) -> frozenset[str]:
    ids: set[str] = set()
    for attrs_match, _inner in _LABEL_RE.findall(html):
        attrs = {k.lower(): v for k, v in parse_attrs(attrs_match)}
        control = attrs.get("for", "").strip()
        if control:
            ids.add(control)
    return frozenset(ids)


def iter_inputs(html: str) -> Iterable[dict[str, str]]:
    for attrs_match in _INPUT_RE.findall(html):
        yield {k.lower(): v for k, v in parse_attrs(attrs_match)}