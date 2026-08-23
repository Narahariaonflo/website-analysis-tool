"""Retention cleanup idempotency tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from adapters.outbound.sqlite.scan_repository import SqliteScanRepository
from application.use_cases.expire_retained_data import ExpireRetainedData
from domain.entities.analysis_run import AnalysisRun, ReportArtifact
from domain.value_objects.enums import ReportFormat, RunState
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.support.recording_logger import RecordingLogger


def test_retention_deletes_expired_reports_and_is_idempotent(tmp_path: Path) -> None:
    """Expired reports are deleted; a second pass does not fail."""
    repo = SqliteScanRepository(tmp_path / "orca.sqlite3")
    store = FilesystemArtifactStore(tmp_path / "artifacts")
    created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        created_at=created,
        updated_at=created,
    )
    run.state = RunState.COMPLETED
    ref = store.save_text(f"{run.tenant_id}/{run.run_id}/report.md", "# done")
    run.add_artifact(
        ReportArtifact(
            artifact_id="art-1",
            run_id=run.run_id,
            format=ReportFormat.MARKDOWN,
            storage_ref=ref,
            checksum="abc",
            retention_until=created + timedelta(days=30),
        ),
    )
    repo.save_run(run)
    use_case = ExpireRetainedData(
        repository=repo,
        artifact_store=store,
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        artifact_retention_days=7,
        report_retention_days=30,
        metadata_retention_days=90,
    )

    first = use_case.execute(now=created + timedelta(days=31))
    second = use_case.execute(now=created + timedelta(days=31))

    assert first == 0
    assert second == 0
    assert store.head(f"{run.tenant_id}/{run.run_id}/report.md") is None


def test_retention_deletes_terminal_metadata_after_ttl(tmp_path: Path) -> None:
    """Metadata expiry removes the run row and remaining objects."""
    repo = SqliteScanRepository(tmp_path / "orca.sqlite3")
    store = FilesystemArtifactStore(tmp_path / "artifacts")
    created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        created_at=created,
        updated_at=created,
    )
    run.state = RunState.COMPLETED
    store.save_text(f"{run.tenant_id}/{run.run_id}/report.md", "# done")
    repo.save_run(run)
    use_case = ExpireRetainedData(
        repository=repo,
        artifact_store=store,
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        artifact_retention_days=7,
        report_retention_days=30,
        metadata_retention_days=90,
    )

    deleted = use_case.execute(now=created + timedelta(days=91))

    assert deleted == 1
    assert repo.get_run(run.tenant_id, run.run_id) is None
    assert store.head(f"{run.tenant_id}/{run.run_id}/report.md") is None
    assert use_case.execute(now=created + timedelta(days=91)) == 0


def test_retention_deletes_expired_evidence_refs(tmp_path: Path) -> None:
    """Evidence objects expire on the artifact retention window."""
    from domain.entities.analysis_run import Evidence, Finding
    from domain.value_objects.enums import EvidenceKind, Severity

    repo = SqliteScanRepository(tmp_path / "orca.sqlite3")
    store = FilesystemArtifactStore(tmp_path / "artifacts")
    created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        created_at=created,
        updated_at=created,
    )
    ref = store.save_text(f"{run.tenant_id}/{run.run_id}/shot.png", "img")
    run.add_findings(
        [
            Finding(
                finding_id="f1",
                category="seo",
                severity=Severity.LOW,
                title="shot",
                description="screenshot evidence",
                fingerprint="seo:shot",
                evidence=[
                    Evidence(
                        evidence_id="e1",
                        kind=EvidenceKind.SCREENSHOT,
                        page_url="https://example.com/",
                        summary="screenshot captured",
                        artifact_ref=ref,
                    ),
                ],
            ),
        ],
    )
    repo.save_run(run)
    use_case = ExpireRetainedData(
        repository=repo,
        artifact_store=store,
        logger=RecordingLogger(),
        metrics=InMemoryMetricsAdapter("test"),
        artifact_retention_days=7,
        report_retention_days=30,
        metadata_retention_days=90,
    )

    use_case.execute(now=created + timedelta(days=8))

    assert store.head(f"{run.tenant_id}/{run.run_id}/shot.png") is None

