"""Parse sitemap and sitemap-index XML, plain or gzip-compressed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Tuple
from xml.parsers import expat
import zlib


_GZIP_MAGIC = b"\x1f\x8b"
_ENTRY_BY_ROOT = {"urlset": "url", "sitemapindex": "sitemap"}
_LOC_DEPTH = 3
# Extensions (image, video, news) stay far below this; every level costs memory.
_MAX_NESTING = 32


class MalformedSitemapError(ValueError):
    """The body is not a well-formed sitemap or sitemap index."""


class SitemapTooLargeError(ValueError):
    """The decompressed body exceeds the configured size."""


@dataclass(frozen=True)
class SitemapDocument:
    """Locations listed by one sitemap; an index lists further sitemaps."""

    is_index: bool
    locations: Tuple[str, ...]


def parse_sitemap(body: bytes, max_bytes: int) -> SitemapDocument:
    """Return the ``<loc>`` entries, rejecting DTDs and oversized gzip."""
    if body.startswith(_GZIP_MAGIC):
        body = _gunzip(body, max_bytes)
    collector = _LocationCollector()
    # No namespace processing: expat would copy the namespace URI into every name.
    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartElementHandler = collector.start
    parser.EndElementHandler = collector.end
    parser.CharacterDataHandler = collector.text
    parser.StartDoctypeDeclHandler = collector.doctype
    try:
        parser.Parse(body, True)
    except (expat.ExpatError, LookupError, ValueError) as exc:
        raise MalformedSitemapError(str(exc)) from exc
    return SitemapDocument(
        is_index=collector.root == "sitemapindex",
        locations=tuple(collector.locations),
    )


def _gunzip(body: bytes, max_bytes: int) -> bytes:
    """Decompress with a hard output bound so a gzip bomb stays small."""
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        payload = decompressor.decompress(body, max_bytes + 1)
    except zlib.error as exc:
        raise MalformedSitemapError("invalid gzip stream") from exc
    if len(payload) > max_bytes:
        raise SitemapTooLargeError("decompressed sitemap exceeds size limit")
    if not decompressor.eof:
        raise MalformedSitemapError("truncated gzip stream")
    return payload


class _LocationCollector:
    """Collect ``urlset/url/loc`` or ``sitemapindex/sitemap/loc`` text only."""

    def __init__(self) -> None:
        self.root = ""
        self.locations: List[str] = []
        self._path: List[str] = []
        self._buffer: List[str] = []

    def start(self, name: str, _attributes: Mapping[str, str]) -> None:
        local = name.rsplit(":", 1)[-1]
        if not self._path:
            if local not in _ENTRY_BY_ROOT:
                raise MalformedSitemapError("root element is not a sitemap")
            self.root = local
        if len(self._path) >= _MAX_NESTING:
            raise MalformedSitemapError("sitemap elements are nested too deeply")
        self._path.append(local)
        self._buffer = []

    def text(self, data: str) -> None:
        self._buffer.append(data)

    def end(self, _name: str) -> None:
        if (
            len(self._path) == _LOC_DEPTH
            and self._path[-1] == "loc"
            and self._path[-2] == _ENTRY_BY_ROOT[self.root]
        ):
            location = "".join(self._buffer).strip()
            if location:
                self.locations.append(location)
        self._path.pop()
        self._buffer = []

    def doctype(self, *_declaration: object) -> None:
        raise MalformedSitemapError("document type declarations are not allowed")
