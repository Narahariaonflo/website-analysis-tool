"""Filesystem artifact immutability and checksum tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from domain.exceptions.errors import ValidationError


def test_filesystem_artifacts_are_immutable_and_checksum_verified(tmp_path: Path) -> None:
    """Local artifacts reject overwrite and reconcile checksum mismatches."""
    store = FilesystemArtifactStore(tmp_path)
    ref = store.save_text("tenant-a/run/report.md", "hello")
    meta = store.head("tenant-a/run/report.md")

    assert Path(ref).exists()
    assert meta is not None
    assert store.read_text("tenant-a/run/report.md") == "hello"
    with pytest.raises(ValidationError, match="immutable"):
        store.save_text("tenant-a/run/report.md", "changed")

    Path(ref).write_text("tampered", encoding="utf-8")
    with pytest.raises(ValidationError, match="checksum mismatch"):
        store.read_text("tenant-a/run/report.md")
    assert store.head("tenant-a/run/report.md") is None


def test_filesystem_prefix_delete_and_ping(tmp_path: Path) -> None:
    """Retention can wipe a tenant/run prefix and ping the artifact root."""
    store = FilesystemArtifactStore(tmp_path)
    store.save_text("tenant-a/run/report.md", "hello")
    store.ping()
    store.delete_reference(str(tmp_path / "tenant-a" / "run" / "report.md"))
    store.save_text("tenant-a/run/report.md", "again")
    store.delete_prefix("tenant-a", "run")
    assert store.head("tenant-a/run/report.md") is None

