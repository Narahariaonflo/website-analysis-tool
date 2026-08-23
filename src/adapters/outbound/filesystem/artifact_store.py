"""Filesystem artifact storage adapter."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Optional

from adapters.outbound.storage_keys import tenant_run_artifact_key, tenant_run_prefix
from domain.exceptions.errors import ValidationError
from ports.outbound.artifact_store import ArtifactMetadata, ArtifactStorePort


class FilesystemArtifactStore(ArtifactStorePort):
    """Store immutable report artifacts under a local directory."""

    def __init__(self, root: Path) -> None:
        """Ensure the artifact root exists."""
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def save_text(self, relative_path: str, content: str) -> str:
        """Persist text content and return the saved path."""
        return self.save_bytes(relative_path, content.encode("utf-8"))

    def read_text(self, relative_path: str) -> str:
        """Load text content from the artifact root."""
        return self.read_bytes(relative_path).decode("utf-8")

    def save_bytes(self, relative_path: str, content: bytes) -> str:
        """Persist binary content once and record its checksum."""
        path = self._path(relative_path)
        if path.exists():
            raise ValidationError("artifact object is immutable")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        digest = sha256(content).hexdigest()
        self._checksum_path(path).write_text(digest, encoding="utf-8")
        return str(path)

    def read_bytes(self, relative_path: str) -> bytes:
        """Load binary content and verify the stored checksum."""
        path = self._path(relative_path)
        if not path.is_file():
            raise ValidationError("artifact object not found")
        payload = path.read_bytes()
        checksum_path = self._checksum_path(path)
        if checksum_path.is_file():
            expected = checksum_path.read_text(encoding="utf-8").strip()
            if sha256(payload).hexdigest() != expected:
                self.delete(relative_path)
                raise ValidationError("artifact checksum mismatch")
        return payload

    def head(self, relative_path: str) -> Optional[ArtifactMetadata]:
        """Return checksum metadata when the file exists."""
        path = self._path(relative_path)
        if not path.is_file():
            return None
        checksum_path = self._checksum_path(path)
        digest = (
            checksum_path.read_text(encoding="utf-8").strip()
            if checksum_path.is_file()
            else sha256(path.read_bytes()).hexdigest()
        )
        return ArtifactMetadata(
            checksum_sha256=digest,
            size_bytes=path.stat().st_size,
            content_type="application/octet-stream",
        )

    def delete(self, relative_path: str) -> None:
        """Idempotently delete an artifact and its checksum sidecar."""
        path = self._path(relative_path)
        checksum_path = self._checksum_path(path)
        if path.exists():
            path.unlink()
        if checksum_path.exists():
            checksum_path.unlink()

    def read_reference(self, storage_ref: str) -> bytes:
        """Load bytes from an absolute path produced by this store."""
        return self.read_bytes(self._relative_from_reference(storage_ref))

    def delete_reference(self, storage_ref: str) -> None:
        """Idempotently delete from an absolute path produced by this store."""
        self.delete(self._relative_from_reference(storage_ref))

    def delete_prefix(self, tenant_id: str, run_id: str) -> None:
        """Delete every file under one tenant/run directory."""
        folder = (self._root / tenant_run_prefix(tenant_id, run_id)).resolve()
        if self._root not in folder.parents or not folder.exists():
            return
        for path in folder.rglob("*"):
            if path.is_file():
                path.unlink()

    def ping(self) -> None:
        """Require a usable artifact root directory."""
        if not self._root.is_dir():
            raise ValidationError("artifact root is not usable")

    def _relative_from_reference(self, storage_ref: str) -> str:
        """Convert an absolute storage reference into a tenant-scoped key."""
        candidate = Path(storage_ref).resolve()
        if self._root not in candidate.parents:
            raise ValidationError("artifact storage_ref is not owned by this store")
        return candidate.relative_to(self._root).as_posix()

    def _path(self, relative_path: str) -> Path:
        """Resolve a tenant-scoped path without allowing root escape."""
        cleaned = tenant_run_artifact_key(relative_path)
        candidate = (self._root / cleaned).resolve()
        if candidate == self._root or self._root not in candidate.parents:
            raise ValidationError("artifact path must remain below artifact root")
        return candidate

    @staticmethod
    def _checksum_path(path: Path) -> Path:
        """Return a sidecar checksum path that preserves dotted filenames."""
        return Path(str(path) + ".sha256")
