"""Resolve page hrefs, separating the ones that are not usable URLs."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, Iterable, Tuple
from urllib.parse import urljoin, urlsplit


MALFORMED_LINKS_SKIPPED = "MALFORMED_LINKS_SKIPPED"
MAX_MALFORMED_LINKS_PER_PAGE = 20
MAX_MALFORMED_HREF_CHARS = 200
_WEB_SCHEMES = ("http:", "https:")
_USERINFO = re.compile(r"//[^/?#]*@")
_UNPRINTABLE = re.compile(r"[\x00-\x20\x7f-\x9f]+")


@dataclass(frozen=True)
class ResolvedLinks:
    """Absolute HTTP(S) links, plus hrefs too broken to resolve."""

    links: Tuple[str, ...] = ()
    malformed: Tuple[str, ...] = ()


def resolve_links(page_url: str, hrefs: Iterable[str]) -> ResolvedLinks:
    """Resolve hrefs against the page, deduplicated and in document order.

    Malformed hrefs are stripped of credentials and control characters, then
    bounded in length and number, because they are copied into reports.
    """
    links: Dict[str, None] = {}
    malformed: Dict[str, None] = {}
    for href in hrefs:
        value = href.strip()
        try:
            absolute = urljoin(page_url, value)
            if not absolute.lower().startswith(_WEB_SCHEMES):
                continue
            parts = urlsplit(absolute)
            # Reading the port is what validates it.
            parts.port
            if not parts.hostname:
                raise ValueError("URL has no host")
        except ValueError:
            if len(malformed) < MAX_MALFORMED_LINKS_PER_PAGE:
                malformed[_printable(value)] = None
            continue
        links[absolute] = None
    return ResolvedLinks(links=tuple(links), malformed=tuple(malformed))


def _printable(href: str) -> str:
    """Make an untrusted href safe to store on one line."""
    redacted = _USERINFO.sub("//[REDACTED]@", href)
    return _UNPRINTABLE.sub(" ", redacted)[:MAX_MALFORMED_HREF_CHARS]
