"""Artifact storage ports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class ArtifactMetadata:
    """Checksum and size metadata for an immutable stored object."""

    checksum_sha256: str
    size_bytes: int
    content_type: str = "application/octet-stream"


class ArtifactStorePort(Protocol):
    """Store published report artifacts."""

    def save_text(self, relative_path: str, content: str) -> str:
        """Persist text content and return its storage reference."""

    def read_text(self, relative_path: str) -> str:
        """Load stored text content."""

    def save_bytes(self, relative_path: str, content: bytes) -> str:
        """Persist binary content and return its storage reference."""

    def read_bytes(self, relative_path: str) -> bytes:
        """Load stored binary content."""

    def head(self, relative_path: str) -> Optional[ArtifactMetadata]:
        """Return metadata when the object exists."""

    def delete(self, relative_path: str) -> None:
        """Idempotently delete an object by relative key."""

    def read_reference(self, storage_ref: str) -> bytes:
        """Load bytes from an opaque adapter storage reference."""

    def delete_reference(self, storage_ref: str) -> None:
        """Idempotently delete an object from an opaque storage reference."""

    def delete_prefix(self, tenant_id: str, run_id: str) -> None:
        """Idempotently delete every object under one tenant/run prefix."""

    def ping(self) -> None:
        """Verify the object store is reachable."""

