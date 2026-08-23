"""Tests for explicit forward-only PostgreSQL migrations."""

from __future__ import annotations

from typing import Any, Optional

from adapters.outbound.postgres.migrations import MIGRATIONS
from adapters.outbound.postgres.migration_runner import PostgresMigrationRunner


class FakeCursor:
    """Record migration SQL for contract assertions."""

    def __init__(self) -> None:
        """Initialize statement storage."""
        self.statements: list[tuple[str, tuple[Any, ...]]] = []
        self.rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> "FakeCursor":
        """Return the cursor context."""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Ignore context exit."""

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        """Record SQL."""
        self.statements.append((sql, params))

    def fetchall(self) -> list[tuple[Any, ...]]:
        """Return already-applied versions."""
        return list(self.rows)

    def fetchone(self) -> Optional[tuple[Any, ...]]:
        """Unused by the migration runner."""
        return None


class FakeConnection:
    """Minimal connection double."""

    def __init__(self, cursor: FakeCursor) -> None:
        """Store the cursor double."""
        self.cursor_obj = cursor
        self.commits = 0

    def __enter__(self) -> "FakeConnection":
        """Return the connection context."""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Ignore context exit."""

    def cursor(self) -> FakeCursor:
        """Return the fake cursor."""
        return self.cursor_obj

    def commit(self) -> None:
        """Count commits."""
        self.commits += 1


def test_migration_runner_applies_pending_versions_under_advisory_lock() -> None:
    """Migrations take an advisory lock and record applied versions."""
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    runner = PostgresMigrationRunner(
        "postgresql://example",
        connect=lambda url: connection,
        migrations=(
            ("0001_init_rls", ("CREATE TABLE analysis_runs (id TEXT)",)),
        ),
    )

    applied = runner.apply()

    assert applied == ("0001_init_rls",)
    sql = " ".join(statement for statement, _ in cursor.statements)
    assert "pg_advisory_lock" in sql
    assert "pg_advisory_unlock" in sql
    assert "CREATE TABLE analysis_runs" in sql
    assert any(
        "INSERT INTO schema_migrations" in statement for statement, _ in cursor.statements
    )


def test_migration_runner_skips_already_applied_versions() -> None:
    """Re-running migrations must not re-apply completed versions."""
    cursor = FakeCursor()
    cursor.rows = [("0001_init_rls",)]
    connection = FakeConnection(cursor)
    runner = PostgresMigrationRunner(
        "postgresql://example",
        connect=lambda url: connection,
        migrations=(
            ("0001_init_rls", ("CREATE TABLE analysis_runs (id TEXT)",)),
        ),
    )

    applied = runner.apply()

    assert applied == ()
    assert not any(
        "CREATE TABLE analysis_runs" in statement for statement, _ in cursor.statements
    )


def test_checked_in_migration_enables_forced_rls() -> None:
    """Production schema must force RLS even for table owners."""
    from adapters.outbound.postgres.migrations import MIGRATIONS

    statements = [item for _, group in MIGRATIONS for item in group]
    assert any("FORCE ROW LEVEL SECURITY" in item for item in statements)
    assert any("analysis_runs_tenant_isolation" in item for item in statements)


def test_durable_queue_migration_uses_skip_locked_and_security_definer() -> None:
    """Dispatchers claim work across tenants without a message broker."""
    statements = [item for version, group in MIGRATIONS if version == "0002_durable_queue" for item in group]
    joined = "\n".join(statements)
    assert "FOR UPDATE SKIP LOCKED" in joined
    assert "SECURITY DEFINER" in joined
    assert "claim_next_analysis_run" in joined
    assert "count_unfinished_analysis_runs" in joined
