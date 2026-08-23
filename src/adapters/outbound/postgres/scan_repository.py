"""PostgreSQL tenant-scoped analysis-run repository."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Sequence

from domain.entities.analysis_run import AnalysisRun
from domain.entities.analysis_run_record import mark_unreadable_run_payload
from domain.exceptions.errors import ValidationError
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.repository import ScanRepositoryPort


class PostgresScanRepository(ScanRepositoryPort):
    """Persist runs in PostgreSQL with tenant predicates and RLS session context."""

    def __init__(
        self,
        database_url: str,
        connect: Optional[Callable[[str], Any]] = None,
        logger: Optional[StructuredLoggerPort] = None,
    ) -> None:
        """Store connection URL and optional injectable connector."""
        if not database_url.strip():
            raise ValidationError("DATABASE_URL must not be empty for production")
        self._database_url = database_url
        self._connect = connect or self._default_connect
        self._logger = logger or _SilentLogger()

    def save_run(self, run: AnalysisRun) -> None:
        """Upsert one tenant-scoped run using optimistic version checks."""
        record = run.to_record()
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                self._set_tenant(cursor, run.tenant_id)
                cursor.execute(
                    """
                    SELECT version FROM analysis_runs
                    WHERE tenant_id = %s AND run_id = %s
                    """,
                    (run.tenant_id, run.run_id),
                )
                row = cursor.fetchone()
                if row is None:
                    if run.version != 1:
                        raise ValidationError("run version conflict")
                    cursor.execute(
                        """
                        INSERT INTO analysis_runs(
                            tenant_id, run_id, payload, version, state, created_at,
                            lease_owner, lease_expires_at, lease_attempt
                        )
                        VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s)
                        """,
                        (run.tenant_id, run.run_id, json.dumps(record), run.version)
                        + _queue_values(run),
                    )
                else:
                    stored_version = int(row[0])
                    if stored_version != run.version:
                        raise ValidationError("run version conflict")
                    next_version = run.version + 1
                    record["version"] = next_version
                    cursor.execute(
                        """
                        UPDATE analysis_runs
                        SET payload = %s::jsonb, version = %s, state = %s
                        WHERE tenant_id = %s AND run_id = %s AND version = %s
                        """,
                        (
                            json.dumps(record),
                            next_version,
                            run.state.value,
                            run.tenant_id,
                            run.run_id,
                            run.version,
                        ),
                    )
                    if getattr(cursor, "rowcount", 1) == 0:
                        raise ValidationError("run version conflict")
                    run.version = next_version
            connection.commit()

    def get_run(self, tenant_id: str, run_id: str) -> Optional[AnalysisRun]:
        """Load one run only when tenant and run identifiers both match."""
        row = self._fetch(
            """
            SELECT payload FROM analysis_runs
            WHERE tenant_id = %s AND run_id = %s
            """,
            (tenant_id, run_id),
            tenant_id=tenant_id,
        )
        if row is None:
            return None
        payload = row[0] if isinstance(row[0], dict) else json.loads(row[0])
        return AnalysisRun.from_record(payload)

    def ping(self) -> None:
        """Run a trivial query against PostgreSQL."""
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")

    def count_unfinished(self) -> int:
        """Count non-terminal runs across tenants via SECURITY DEFINER."""
        row = self._fetch("SELECT count_unfinished_analysis_runs()", ())
        return int(row[0]) if row else 0

    def count_active_leases(self, now: datetime) -> int:
        """Count live leases across tenants via SECURITY DEFINER."""
        row = self._fetch(
            "SELECT count_active_analysis_run_leases(%s)",
            (_aware(now),),
        )
        return int(row[0]) if row else 0

    def claim_run(
        self,
        worker_id: str,
        application_version: str,
        lease_seconds: int,
        now: datetime,
        max_attempts: int,
    ) -> Optional[AnalysisRun]:
        """Claim one eligible run using FOR UPDATE SKIP LOCKED."""
        row = self._fetch(
            """
            SELECT tenant_id, run_id, payload
            FROM claim_next_analysis_run(%s, %s, %s, %s)
            """,
            (worker_id, application_version, lease_seconds, _aware(now)),
        )
        if row is None:
            return None
        tenant_id = str(row[0])
        run_id = str(row[1])
        payload: object = {}
        try:
            payload = row[2] if isinstance(row[2], dict) else json.loads(row[2])
            run = AnalysisRun.from_record(payload)
        except (ValueError, KeyError, TypeError, ValidationError, json.JSONDecodeError):
            self._logger.warning(
                "dispatch.claim_payload_skipped",
                {"tenant_id": tenant_id, "scan_run_id": run_id},
            )
            self._mark_unreadable(tenant_id, run_id, payload)
            return None
        if run.lease is not None and run.lease.attempt > max_attempts:
            run.set_failure("lease attempts exhausted")
            self.save_run(run)
            return None
        return run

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
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                self._set_tenant(cursor, tenant_id)
                cursor.execute(
                    """
                    SELECT lease_owner FROM analysis_runs
                    WHERE tenant_id = %s AND run_id = %s
                    """,
                    (tenant_id, run_id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise ValidationError("run_id not found")
                owner = row[0]
                if owner != worker_id:
                    raise ValidationError("lease owner mismatch")
                cursor.execute(
                    """
                    UPDATE analysis_runs
                    SET lease_expires_at = %s
                    WHERE tenant_id = %s AND run_id = %s AND lease_owner = %s
                    """,
                    (expires, tenant_id, run_id, worker_id),
                )
                if getattr(cursor, "rowcount", 1) == 0:
                    raise ValidationError("lease owner mismatch")
            connection.commit()

    def list_runs(self) -> Sequence[AnalysisRun]:
        """Load all run payloads via SECURITY DEFINER for retention."""
        rows: list[tuple[Any, ...]] = []
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT payload FROM list_analysis_run_payloads()")
                rows = list(cursor.fetchall())
        runs = []
        for row in rows:
            payload = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            try:
                runs.append(AnalysisRun.from_record(payload))
            except (ValueError, KeyError, TypeError, ValidationError):
                self._logger.warning(
                    "retention.payload_skipped",
                    {"reason": "unreadable"},
                )
        return tuple(runs)

    def delete_run(self, tenant_id: str, run_id: str) -> None:
        """Delete one run under RLS tenant context."""
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                self._set_tenant(cursor, tenant_id)
                cursor.execute(
                    "DELETE FROM analysis_runs WHERE tenant_id = %s AND run_id = %s",
                    (tenant_id, run_id),
                )
            connection.commit()

    def _mark_unreadable(
        self,
        tenant_id: str,
        run_id: str,
        payload: object,
    ) -> None:
        """Persist FAILED for one claimed row without AnalysisRun.from_record."""
        record = mark_unreadable_run_payload(payload, tenant_id, run_id)
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                self._set_tenant(cursor, tenant_id)
                cursor.execute(
                    """
                    UPDATE analysis_runs
                    SET payload = %s::jsonb, state = %s, version = %s,
                        lease_owner = NULL, lease_expires_at = NULL,
                        lease_attempt = 0
                    WHERE tenant_id = %s AND run_id = %s
                    """,
                    (
                        json.dumps(record),
                        record["state"],
                        record["version"],
                        tenant_id,
                        run_id,
                    ),
                )
            connection.commit()

    def _fetch(
        self,
        sql: str,
        params: tuple[Any, ...],
        tenant_id: Optional[str] = None,
    ) -> Optional[tuple[Any, ...]]:
        """Execute one query and return the first row."""
        with self._connect(self._database_url) as connection:
            with connection.cursor() as cursor:
                if tenant_id is not None:
                    self._set_tenant(cursor, tenant_id)
                cursor.execute(sql, params)
                return cursor.fetchone()

    @staticmethod
    def _set_tenant(cursor: Any, tenant_id: str) -> None:
        """Bind RLS session context for the current transaction."""
        if not tenant_id.strip():
            raise ValidationError("tenant_id must not be empty")
        cursor.execute(
            "SELECT set_config('app.tenant_id', %s, true)",
            (tenant_id,),
        )

    @staticmethod
    def _default_connect(database_url: str) -> Any:
        """Connect through psycopg when the production extra is installed."""
        try:
            import psycopg
        except ImportError as exc:
            raise ValidationError(
                "psycopg is required for staging/production persistence",
            ) from exc
        return psycopg.connect(database_url)


def _queue_values(run: AnalysisRun) -> tuple[Any, ...]:
    """Return denormalized queue columns kept in sync with the JSON payload."""
    return (
        run.state.value,
        run.created_at,
        run.lease.owner_id if run.lease else None,
        run.lease.expires_at if run.lease else None,
        run.lease.attempt if run.lease else 0,
    )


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
