"""SQLite repository adapter."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Sequence

from domain.entities.analysis_run import AnalysisRun
from domain.entities.analysis_run_record import (
    mark_unreadable_run_payload,
    parse_iso_datetime,
)
from domain.exceptions.errors import ValidationError
from domain.services.work_queue import TERMINAL_RUN_STATES, is_claimable
from domain.value_objects.work_lease import WorkLease
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.repository import ScanRepositoryPort

_TERMINAL = tuple(state.value for state in TERMINAL_RUN_STATES)


class SqliteScanRepository(ScanRepositoryPort):
    """Persist scan runs in SQLite as JSON payloads with durable leases."""

    def __init__(
        self,
        database_path: Path,
        logger: Optional[StructuredLoggerPort] = None,
    ) -> None:
        """Initialize the repository and ensure the schema exists."""
        self._database_path = database_path
        self._logger = logger or _SilentLogger()
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def save_run(self, run: AnalysisRun) -> None:
        """Persist a run payload with optimistic version checks."""
        with sqlite3.connect(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT payload FROM analysis_runs
                WHERE tenant_id = ? AND run_id = ?
                """,
                (run.tenant_id, run.run_id),
            ).fetchone()
            record = run.to_record()
            if row is None:
                if run.version != 1:
                    raise ValidationError("run version conflict")
                self._insert(connection, run, record)
            else:
                stored = json.loads(row[0])
                if int(stored.get("version", 1)) != run.version:
                    raise ValidationError("run version conflict")
                run.version += 1
                record["version"] = run.version
                connection.execute(
                    """
                    UPDATE analysis_runs
                    SET payload = ?, state = ?, version = ?
                    WHERE tenant_id = ? AND run_id = ?
                    """,
                    (
                        json.dumps(record),
                        run.state.value,
                        run.version,
                        run.tenant_id,
                        run.run_id,
                    ),
                )

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        """Load a run by tenant and identifier."""
        with sqlite3.connect(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT payload FROM analysis_runs
                WHERE tenant_id = ? AND run_id = ?
                """,
                (tenant_id, run_id),
            ).fetchone()
        if row is None:
            return None
        return AnalysisRun.from_record(json.loads(row[0]))

    def ping(self) -> None:
        """Open the database and run a trivial query."""
        with sqlite3.connect(self._database_path) as connection:
            connection.execute("SELECT 1")

    def count_unfinished(self) -> int:
        """Count runs that are not terminal."""
        with sqlite3.connect(self._database_path) as connection:
            row = connection.execute(
                f"""
                SELECT COUNT(*) FROM analysis_runs
                WHERE state NOT IN ({",".join("?" for _ in _TERMINAL)})
                """,
                _TERMINAL,
            ).fetchone()
        return int(row[0]) if row else 0

    def count_active_leases(self, now: datetime) -> int:
        """Count runs holding an unexpired lease."""
        with sqlite3.connect(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) FROM analysis_runs
                WHERE lease_expires_at IS NOT NULL AND lease_expires_at > ?
                """,
                (_aware(now).isoformat(),),
            ).fetchone()
        return int(row[0]) if row else 0

    def claim_run(
        self,
        worker_id: str,
        application_version: str,
        lease_seconds: int,
        now: datetime,
        max_attempts: int,
    ) -> Optional[AnalysisRun]:
        """Claim the oldest eligible run under an exclusive write lock."""
        now = _aware(now)
        with sqlite3.connect(
            self._database_path,
            isolation_level="IMMEDIATE",
        ) as connection:
            rows = connection.execute(
                f"""
                SELECT tenant_id, run_id, payload, lease_owner, lease_expires_at,
                    lease_attempt
                FROM analysis_runs
                WHERE state NOT IN ({",".join("?" for _ in _TERMINAL)})
                ORDER BY created_at ASC
                """,
                _TERMINAL,
            ).fetchall()
            for tenant_id, run_id, payload, lease_owner, lease_expires, lease_attempt in rows:
                data: object = {}
                try:
                    data = json.loads(payload)
                    run = AnalysisRun.from_record(data)
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    ValidationError,
                    json.JSONDecodeError,
                ):
                    self._logger.warning(
                        "dispatch.claim_payload_skipped",
                        {"tenant_id": tenant_id, "scan_run_id": run_id},
                    )
                    failed = mark_unreadable_run_payload(
                        data if isinstance(data, dict) else {},
                        tenant_id,
                        run_id,
                    )
                    connection.execute(
                        """
                        UPDATE analysis_runs
                        SET payload = ?, state = ?, version = ?,
                            lease_owner = NULL, lease_expires_at = NULL,
                            lease_attempt = 0
                        WHERE tenant_id = ? AND run_id = ?
                        """,
                        (
                            json.dumps(failed),
                            failed["state"],
                            failed["version"],
                            tenant_id,
                            run_id,
                        ),
                    )
                    continue
                _apply_lease_columns(run, lease_owner, lease_expires, lease_attempt)
                if not is_claimable(run.state, run.lease, now):
                    continue
                attempt = 1 if run.lease is None else run.lease.attempt + 1
                if attempt > max_attempts:
                    run.set_failure("lease attempts exhausted")
                    self._upsert(connection, run, run.to_record())
                    continue
                expires = now + timedelta(seconds=lease_seconds)
                run.assign_lease(worker_id, expires, attempt, application_version)
                record = run.to_record()
                self._upsert(connection, run, record)
                return run
        return None

    def heartbeat(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str,
        now: datetime,
        lease_seconds: int,
    ) -> None:
        """Extend lease columns only when the caller still owns the lease."""
        expires = _aware(now) + timedelta(seconds=lease_seconds)
        with sqlite3.connect(self._database_path) as connection:
            row = connection.execute(
                """
                SELECT lease_owner FROM analysis_runs
                WHERE tenant_id = ? AND run_id = ?
                """,
                (tenant_id, run_id),
            ).fetchone()
            if row is None:
                raise ValidationError("run_id not found")
            if row[0] != worker_id:
                raise ValidationError("lease owner mismatch")
            updated = connection.execute(
                """
                UPDATE analysis_runs
                SET lease_expires_at = ?
                WHERE tenant_id = ? AND run_id = ? AND lease_owner = ?
                """,
                (expires.isoformat(), tenant_id, run_id, worker_id),
            )
            if updated.rowcount == 0:
                raise ValidationError("lease owner mismatch")

    def list_runs(self) -> Sequence[AnalysisRun]:
        """Load every stored run for retention processing."""
        with sqlite3.connect(self._database_path) as connection:
            rows = connection.execute("SELECT payload FROM analysis_runs").fetchall()
        runs = []
        for row in rows:
            try:
                runs.append(AnalysisRun.from_record(json.loads(row[0])))
            except (ValueError, KeyError, TypeError, ValidationError, json.JSONDecodeError):
                self._logger.warning(
                    "retention.payload_skipped",
                    {"reason": "unreadable"},
                )
        return tuple(runs)

    def delete_run(self, tenant_id: str, run_id: str) -> None:
        """Delete one run row if it exists."""
        with sqlite3.connect(self._database_path) as connection:
            connection.execute(
                "DELETE FROM analysis_runs WHERE tenant_id = ? AND run_id = ?",
                (tenant_id, run_id),
            )

    def _initialize(self) -> None:
        """Create the backing table when missing."""
        with sqlite3.connect(self._database_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS analysis_runs (
                    tenant_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    state TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    lease_owner TEXT,
                    lease_expires_at TEXT,
                    lease_attempt INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, run_id)
                )
                """,
            )
            self._ensure_columns(connection)

    @staticmethod
    def _ensure_columns(connection: sqlite3.Connection) -> None:
        """Add lease columns to older local databases."""
        existing = {
            row[1]
            for row in connection.execute("PRAGMA table_info(analysis_runs)").fetchall()
        }
        statements = {
            "state": "ALTER TABLE analysis_runs ADD COLUMN state TEXT NOT NULL DEFAULT 'ACCEPTED'",
            "version": "ALTER TABLE analysis_runs ADD COLUMN version INTEGER NOT NULL DEFAULT 1",
            "lease_owner": "ALTER TABLE analysis_runs ADD COLUMN lease_owner TEXT",
            "lease_expires_at": "ALTER TABLE analysis_runs ADD COLUMN lease_expires_at TEXT",
            "lease_attempt": (
                "ALTER TABLE analysis_runs ADD COLUMN lease_attempt INTEGER NOT NULL DEFAULT 0"
            ),
            "created_at": (
                "ALTER TABLE analysis_runs ADD COLUMN created_at TEXT NOT NULL DEFAULT ''"
            ),
        }
        for name, statement in statements.items():
            if name not in existing:
                connection.execute(statement)

    @staticmethod
    def _lease_row(run: AnalysisRun) -> tuple[Optional[str], Optional[str], int]:
        """Queue columns derived from the in-memory lease."""
        if run.lease is None:
            return None, None, 0
        return (
            run.lease.owner_id,
            run.lease.expires_at.isoformat(),
            run.lease.attempt,
        )

    def _insert(
        self,
        connection: sqlite3.Connection,
        run: AnalysisRun,
        record: dict,
    ) -> None:
        """Insert a new run including lease columns from the entity."""
        lease_owner, lease_expires, lease_attempt = self._lease_row(run)
        connection.execute(
            """
            INSERT INTO analysis_runs(
                tenant_id, run_id, payload, state, version,
                lease_owner, lease_expires_at, lease_attempt, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run.tenant_id,
                run.run_id,
                json.dumps(record),
                run.state.value,
                run.version,
                lease_owner,
                lease_expires,
                lease_attempt,
                run.created_at.isoformat(),
            ),
        )

    def _upsert(
        self,
        connection: sqlite3.Connection,
        run: AnalysisRun,
        record: dict,
    ) -> None:
        """Insert or replace one run including queue columns."""
        lease_owner, lease_expires, lease_attempt = self._lease_row(run)
        connection.execute(
            """
            INSERT OR REPLACE INTO analysis_runs(
                tenant_id, run_id, payload, state, version,
                lease_owner, lease_expires_at, lease_attempt, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run.tenant_id,
                run.run_id,
                json.dumps(record),
                run.state.value,
                run.version,
                lease_owner,
                lease_expires,
                lease_attempt,
                run.created_at.isoformat(),
            ),
        )


def _apply_lease_columns(
    run: AnalysisRun,
    lease_owner: object,
    lease_expires: object,
    lease_attempt: object,
) -> None:
    """Prefer durable lease columns over payload when claiming."""
    owner = str(lease_owner).strip() if lease_owner else ""
    if not owner or lease_expires in (None, ""):
        run.lease = None
        return
    expires = (
        lease_expires
        if isinstance(lease_expires, datetime)
        else parse_iso_datetime(lease_expires)
    )
    expires = _aware(expires)
    attempt = int(lease_attempt or 0)
    if attempt < 1:
        attempt = run.lease.attempt if run.lease is not None else 1
    application_version = (
        run.lease.application_version if run.lease is not None else "unknown"
    )
    run.lease = WorkLease(owner, expires, attempt, application_version)


def _aware(value: datetime) -> datetime:
    """Treat naive timestamps as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class _SilentLogger:
    """No-op logger used when the repository is constructed in tests."""

    def debug(self, event: str, context: Optional[object] = None) -> None:
        """Ignore debug events."""

    def info(self, event: str, context: Optional[object] = None) -> None:
        """Ignore info events."""

    def warning(self, event: str, context: Optional[object] = None) -> None:
        """Ignore warning events."""

    def error(self, event: str, context: Optional[object] = None) -> None:
        """Ignore error events."""
