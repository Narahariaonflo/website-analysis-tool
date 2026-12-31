"""Unit tests for production persistence adapter contracts."""

from __future__ import annotations

from hashlib import sha256
from typing import Any, Optional

import pytest

from adapters.outbound.postgres.scan_repository import PostgresScanRepository
from adapters.outbound.s3.artifact_store import S3ArtifactStore
from domain.entities.analysis_run import AnalysisRun
from domain.exceptions.errors import ValidationError
from domain.value_objects.scan import ScanPreferences, TargetUrl


class FakeCursor:
    """Capture SQL executed by the postgres adapter."""

    def __init__(self, row: Optional[tuple[Any, ...]] = None) -> None:
        """Initialize optional fetch result."""
        self.row = row
        self.rows: list[tuple[Any, ...]] = []
        self.statements: list[tuple[str, tuple[Any, ...]]] = []
        self.rowcount = 1

    def __enter__(self) -> "FakeCursor":
        """Return the cursor context."""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Ignore context exit."""

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        """Record SQL and parameters."""
        self.statements.append((sql, params))

    def fetchone(self) -> Optional[tuple[Any, ...]]:
        """Return the configured row."""
        return self.row

    def fetchall(self) -> list[tuple[Any, ...]]:
        """Return configured result rows."""
        return list(self.rows)


class FakeConnection:
    """Minimal DB connection double."""

    def __init__(self, cursor: FakeCursor) -> None:
        """Store the cursor double."""
        self.cursor_obj = cursor
        self.committed = False

    def __enter__(self) -> "FakeConnection":
        """Return the connection context."""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Ignore context exit."""

    def cursor(self) -> FakeCursor:
        """Return the fake cursor."""
        return self.cursor_obj

    def commit(self) -> None:
        """Mark commit."""
        self.committed = True


class FakeS3Client:
    """In-memory S3 client double."""

    def __init__(self) -> None:
        """Initialize object storage."""
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.get_calls = 0

    def put_object(self, **kwargs: Any) -> None:
        """Store an object and its metadata."""
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        """Return object metadata or raise if missing."""
        item = self.objects[(Bucket, Key)]
        body = item["Body"]
        return {
            "Metadata": item.get("Metadata") or {},
            "ContentLength": len(body),
            "ContentType": item.get("ContentType", "application/octet-stream"),
        }

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        """Load an object body."""
        self.get_calls += 1
        item = self.objects[(Bucket, Key)]

        class Body:
            """Bytes body adapter."""

            def read(self) -> bytes:
                return item["Body"]

        return {"Body": Body(), "Metadata": item.get("Metadata") or {}}

    def delete_object(self, Bucket: str, Key: str) -> None:
        """Idempotently delete an object."""
        self.objects.pop((Bucket, Key), None)

    def head_bucket(self, Bucket: str) -> dict[str, str]:
        """Pretend the bucket exists."""
        return {"Bucket": Bucket}

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        """List stored keys under a prefix."""
        prefix = kwargs.get("Prefix", "")
        contents = [
            {"Key": key}
            for (bucket, key) in self.objects
            if bucket == kwargs["Bucket"] and key.startswith(prefix)
        ]
        return {"Contents": contents, "IsTruncated": False}


def test_postgres_repository_scopes_queries_by_tenant() -> None:
    """Reads and writes must include tenant_id in the primary key path."""
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    repo = PostgresScanRepository(
        "postgresql://example",
        connect=lambda url: connection,
    )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
    )

    repo.save_run(run)

    assert any("set_config('app.tenant_id'" in sql for sql, _ in cursor.statements)
    assert any("tenant_id" in sql and "run_id" in sql for sql, _ in cursor.statements)
    assert cursor.statements[-1][1][0] == "tenant-a"


def test_s3_artifact_store_uses_bucket_prefix_and_blocks_escape() -> None:
    """Artifacts should stay under the configured key prefix."""
    client = FakeS3Client()
    store = S3ArtifactStore("reports", client_factory=lambda: client)
    ref = store.save_text("tenant-a/run/report.md", "# hi")

    assert ref == "s3://reports/artifacts/tenant-a/run/report.md"
    assert store.read_text("tenant-a/run/report.md") == "# hi"
    with pytest.raises(Exception, match="artifact path"):
        store.save_text("../escape.md", "nope")


def test_s3_objects_are_private_immutable_and_checksummed() -> None:
    """Published objects cannot be overwritten and must verify SHA-256."""
    client = FakeS3Client()
    store = S3ArtifactStore("reports", client_factory=lambda: client)
    store.save_bytes("tenant-a/run/report.md", b"one")
    assert client.get_calls == 0

    put = next(iter(client.objects.values()))
    assert put["ACL"] == "private"
    assert put["Metadata"]["sha256"] == sha256(b"one").hexdigest()
    with pytest.raises(ValidationError, match="immutable"):
        store.save_bytes("tenant-a/run/report.md", b"two")

    key = ("reports", "artifacts/tenant-a/run/report.md")
    client.objects[key]["Body"] = b"tampered"
    with pytest.raises(ValidationError, match="checksum mismatch"):
        store.read_bytes("tenant-a/run/report.md")
    assert key not in client.objects


def test_postgres_save_update_does_not_overwrite_lease_columns() -> None:
    """Progress saves must leave heartbeat-owned lease columns intact."""
    cursor = FakeCursor(row=(1,))
    connection = FakeConnection(cursor)
    repo = PostgresScanRepository(
        "postgresql://example",
        connect=lambda url: connection,
    )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        version=1,
    )
    repo.save_run(run)
    update_sql = next(sql for sql, _ in cursor.statements if "UPDATE analysis_runs" in sql)
    assert "lease_owner" not in update_sql
    assert "lease_expires_at" not in update_sql
    assert "lease_attempt" not in update_sql


def test_postgres_heartbeat_updates_lease_expiry_only() -> None:
    """Lease refresh must not bump payload version."""
    cursor = FakeCursor(row=("worker-a",))
    connection = FakeConnection(cursor)
    repo = PostgresScanRepository(
        "postgresql://example",
        connect=lambda url: connection,
    )
    from datetime import datetime, timezone

    repo.heartbeat(
        "tenant-a",
        "run-1",
        "worker-a",
        datetime.now(timezone.utc),
        60,
    )
    update_sql = next(s for s, _ in cursor.statements if "UPDATE analysis_runs" in s)
    assert "SET lease_expires_at" in update_sql
    assert "version" not in update_sql
    assert "payload" not in update_sql


def test_postgres_save_rejects_stale_versions() -> None:
    """Optimistic version checks must fail closed on conflict."""
    cursor = FakeCursor(row=(2,))
    connection = FakeConnection(cursor)
    repo = PostgresScanRepository(
        "postgresql://example",
        connect=lambda url: connection,
    )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        version=1,
    )

    with pytest.raises(ValidationError, match="version conflict"):
        repo.save_run(run)


def test_s3_ping_prefix_delete_and_reference_delete() -> None:
    """Retention helpers operate on s3:// references and tenant prefixes."""
    client = FakeS3Client()
    store = S3ArtifactStore("reports", client_factory=lambda: client)
    ref = store.save_text("tenant-a/run/report.md", "# hi")
    store.ping()
    store.delete_reference(ref)
    assert store.head("tenant-a/run/report.md") is None
    store.save_text("tenant-a/run/report.md", "# hi")
    store.delete_prefix("tenant-a", "run")
    assert store.head("tenant-a/run/report.md") is None


def test_postgres_privileged_queue_helpers_do_not_set_tenant() -> None:
    """Ping and queue counts use SECURITY DEFINER entrypoints."""
    cursor = FakeCursor(row=(2,))
    connection = FakeConnection(cursor)
    repo = PostgresScanRepository(
        "postgresql://example",
        connect=lambda url: connection,
    )
    from datetime import datetime, timezone

    repo.ping()
    assert repo.count_unfinished() == 2
    assert repo.count_active_leases(datetime.now(timezone.utc)) == 2
    sql = " ".join(statement for statement, _ in cursor.statements)
    assert "SELECT 1" in sql
    assert "count_unfinished_analysis_runs" in sql
    assert "count_active_analysis_run_leases" in sql
    assert "set_config('app.tenant_id'" not in sql

