"""SQLite optimistic-version contract tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from adapters.outbound.sqlite.scan_repository import SqliteScanRepository
from domain.entities.analysis_run import AnalysisRun
from domain.exceptions.errors import ValidationError
from domain.value_objects.scan import ScanPreferences, TargetUrl


def test_sqlite_rejects_stale_run_versions(tmp_path: Path) -> None:
    """Concurrent stale writes must not replace a newer run payload."""
    repo = SqliteScanRepository(tmp_path / "orca.sqlite3")
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )
    repo.save_run(run)
    repo.save_run(run)
    stale = AnalysisRun.from_record({**run.to_record(), "version": 1})

    with pytest.raises(ValidationError, match="version conflict"):
        repo.save_run(stale)

    loaded = repo.get_run("tenant-a", run.run_id)
    assert loaded is not None
    assert loaded.version == 2
    assert repo.get_run("tenant-b", run.run_id) is None
