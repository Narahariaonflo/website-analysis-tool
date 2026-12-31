"""The crawl boundary: scheme, hostname, and effective port."""

from __future__ import annotations

from typing import Tuple
from urllib.parse import urlsplit


def url_origin(url: str) -> Tuple[str, str, int]:
    """Return the normalized origin; raises ``ValueError`` when malformed."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    return (
        scheme,
        (parts.hostname or "").lower(),
        parts.port or (443 if scheme == "https" else 80),
    )
