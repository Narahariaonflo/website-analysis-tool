"""Durable SQLite lease claim, heartbeat, and reclaim tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from adapters.outbound.sqlite.scan_repository import SqliteScanRepository
from domain.entities.analysis_run import AnalysisRun
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import RunState
from domain.value_objects.scan import ScanPreferences, TargetUrl


def _repo(tmp_path: Path) -> SqliteScanRepository:
    """Create a fresh SQLite repository."""
    return SqliteScanRepository(tmp_path / "orca.sqlite3")


def _run(tenant: str = "tenant-a") -> AnalysisRun:
    """Create an accepted run."""
    return AnalysisRun(
        tenant_id=tenant,
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )


def test_claim_assigns_lease_and_skips_live_claims(tmp_path: Path) -> None:
    """A live lease cannot be stolen by another worker."""
    repo = _repo(tmp_path)
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)

    first = repo.claim_run("worker-a", "0.1.0", 60, now, max_attempts=3)
    second = repo.claim_run("worker-b", "0.1.0", 60, now, max_attempts=3)

    assert first is not None
    assert first.run_id == run.run_id
    assert first.lease is not None
    assert first.lease.owner_id == "worker-a"
    assert first.lease.attempt == 1
    assert second is None


def test_expired_lease_is_reclaimed_by_another_worker(tmp_path: Path) -> None:
    """Worker failure is recovered by reclaiming an expired lease."""
    repo = _repo(tmp_path)
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)
    repo.claim_run("worker-a", "0.1.0", 60, now, max_attempts=3)

    later = now + timedelta(seconds=61)
    claimed = repo.claim_run("worker-b", "0.1.0", 60, later, max_attempts=3)

    assert claimed is not None
    assert claimed.lease is not None
    assert claimed.lease.owner_id == "worker-b"
    assert claimed.lease.attempt == 2


def test_heartbeat_extends_lease_so_it_is_not_reclaimed(tmp_path: Path) -> None:
    """Heartbeats keep a live worker's lease exclusive."""
    repo = _repo(tmp_path)
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)
    claimed = repo.claim_run("worker-a", "0.1.0", 60, now, max_attempts=3)
    assert claimed is not None
    heartbeat_at = now + timedelta(seconds=50)
    repo.heartbeat(run.tenant_id, run.run_id, "worker-a", heartbeat_at, 60)

    stolen = repo.claim_run(
        "worker-b",
        "0.1.0",
        60,
        heartbeat_at + timedelta(seconds=10),
        max_attempts=3,
    )
    assert stolen is None


def test_exhausted_lease_attempts_fail_the_run(tmp_path: Path) -> None:
    """Runs that exceed reclaim attempts become FAILED."""
    repo = _repo(tmp_path)
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)
    repo.claim_run("w1", "0.1.0", 1, now, max_attempts=1)
    later = now + timedelta(seconds=2)
    claimed = repo.claim_run("w2", "0.1.0", 1, later, max_attempts=1)
    loaded = repo.get_run(run.tenant_id, run.run_id)

    assert claimed is None
    assert loaded is not None
    assert loaded.state is RunState.FAILED
    assert loaded.failure_reason == "lease attempts exhausted"


def test_heartbeat_then_stale_version_save_run_succeeds(tmp_path: Path) -> None:
    """Coverage saves must not conflict with lease-column heartbeats."""
    repo = _repo(tmp_path)
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)
    claimed = repo.claim_run("worker-a", "0.1.0", 60, now, max_attempts=3)
    assert claimed is not None
    pre_heartbeat_version = claimed.version
    repo.heartbeat(
        run.tenant_id,
        run.run_id,
        "worker-a",
        now + timedelta(seconds=50),
        60,
    )
    claimed.version = pre_heartbeat_version
    repo.save_run(claimed)
    loaded = repo.get_run(run.tenant_id, run.run_id)
    assert loaded is not None
    assert loaded.version == pre_heartbeat_version + 1
    stolen = repo.claim_run(
        "worker-b",
        "0.1.0",
        60,
        now + timedelta(seconds=55),
        max_attempts=3,
    )
    assert stolen is None


def test_heartbeat_rejects_missing_run(tmp_path: Path) -> None:
    """Heartbeats fail closed when the run row is gone."""
    repo = _repo(tmp_path)
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError, match="run_id not found"):
        repo.heartbeat("tenant-a", "missing", "worker-a", now, 60)


def test_heartbeat_rejects_foreign_owner(tmp_path: Path) -> None:
    """A worker cannot heartbeat a lease it does not own."""
    repo = _repo(tmp_path)
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)
    repo.claim_run("worker-a", "0.1.0", 60, now, max_attempts=3)

    with pytest.raises(ValidationError, match="lease owner mismatch"):
        repo.heartbeat(run.tenant_id, run.run_id, "worker-b", now, 60)


def test_ping_and_counts(tmp_path: Path) -> None:
    """Admission counters distinguish queued work from live leases."""
    repo = _repo(tmp_path)
    repo.ping()
    run = _run()
    repo.save_run(run)
    now = datetime.now(timezone.utc)
    assert repo.count_unfinished() == 1
    assert repo.count_active_leases(now) == 0
    repo.claim_run("worker-a", "0.1.0", 60, now, max_attempts=3)
    assert repo.count_active_leases(now) == 1
