"""Skip malformed and non-document crawl candidates without failing the run."""

from __future__ import annotations

from typing import FrozenSet, Optional
from urllib.parse import parse_qsl, urlsplit


class CandidateUrlSanitizer:
    """Classify whether a discovered URL may enter the HTTP frontier or scan queue."""

    def __init__(
        self,
        non_document_extensions: FrozenSet[str],
        non_document_query_parameters: FrozenSet[str],
    ) -> None:
        """Store configured skip tokens."""
        self._extensions = non_document_extensions
        self._query_names = non_document_query_parameters

    def skip_reason(self, url: str, *, is_seed: bool = False) -> Optional[str]:
        """Return a skip code, or None when the URL may continue.

        The submitted seed URL is not dropped for extension or query rules.
        Target Policy is applied later; this helper never performs network I/O.
        """
        if not url or not url.strip():
            return "MALFORMED_URL"
        try:
            parts = urlsplit(url)
        except ValueError:
            return "MALFORMED_URL"
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"}:
            return "UNSUPPORTED_SCHEME"
        if not parts.hostname:
            return "MALFORMED_URL"
        if is_seed:
            return None
        path = (parts.path or "/").rstrip("/").lower()
        name = path.rsplit("/", 1)[-1]
        if "." in name:
            extension = name.rsplit(".", 1)[-1]
            if extension in self._extensions:
                return "NON_DOCUMENT_EXTENSION"
        query_names = {
            key.lower() for key, _value in parse_qsl(parts.query, keep_blank_values=True)
        }
        if query_names.intersection(self._query_names):
            return "NON_DOCUMENT_QUERY"
        return None
