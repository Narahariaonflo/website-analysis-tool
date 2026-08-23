"""Backup/restore rehearsal for local durable state."""

from __future__ import annotations

import shutil
from pathlib import Path

from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from adapters.outbound.sqlite.scan_repository import SqliteScanRepository
from domain.entities.analysis_run import AnalysisRun
from domain.value_objects.scan import ScanPreferences, TargetUrl


def test_sqlite_and_filesystem_restore_preserves_run_and_artifact(
    tmp_path: Path,
) -> None:
    """A copied database and artifact tree reconstitutes accepted work."""
    source = tmp_path / "source"
    restored = tmp_path / "restored"
    db = source / "orca.sqlite3"
    artifacts = source / "artifacts"
    repo = SqliteScanRepository(db)
    store = FilesystemArtifactStore(artifacts)
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    store.save_text(f"{run.tenant_id}/{run.run_id}/report.md", "hello")
    repo.save_run(run)

    shutil.copytree(source, restored)
    restored_repo = SqliteScanRepository(restored / "orca.sqlite3")
    restored_store = FilesystemArtifactStore(restored / "artifacts")
    loaded = restored_repo.get_run(run.tenant_id, run.run_id)

    assert loaded is not None
    assert loaded.run_id == run.run_id
    assert restored_store.read_text(f"{run.tenant_id}/{run.run_id}/report.md") == "hello"
