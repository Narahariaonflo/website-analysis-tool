"""Forward-only PostgreSQL schema migrations."""

from __future__ import annotations

from typing import Callable, Sequence, Tuple

from adapters.outbound.postgres.migrations import MIGRATIONS
from domain.exceptions.errors import ValidationError


_ADVISORY_LOCK_KEY = 87231022


class PostgresMigrationRunner:
    """Apply reviewed forward-only SQL. Never invoked from application startup."""

    def __init__(
        self,
        database_url: str,
        connect: Callable[[str], object],
        migrations: Sequence[Tuple[str, Sequence[str]]] = MIGRATIONS,
    ) -> None:
        """Store connection factory and ordered migration scripts."""
        if not database_url.strip():
            raise ValidationError("DATABASE_URL must not be empty for migrations")
        self._database_url = database_url
        self._connect = connect
        self._migrations = tuple(migrations)

    def apply(self) -> Tuple[str, ...]:
        """Apply pending migrations under a PostgreSQL advisory lock."""
        applied: list[str] = []
        with self._connect(self._database_url) as connection:
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_lock(%s)", (_ADVISORY_LOCK_KEY,))
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS schema_migrations (
                            version TEXT PRIMARY KEY,
                            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        )
                        """,
                    )
                    cursor.execute("SELECT version FROM schema_migrations")
                    existing = {row[0] for row in cursor.fetchall()}
                    for version, statements in self._migrations:
                        if version in existing:
                            continue
                        for statement in statements:
                            cursor.execute(statement)
                        cursor.execute(
                            "INSERT INTO schema_migrations(version) VALUES (%s)",
                            (version,),
                        )
                        applied.append(version)
                connection.commit()
            finally:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT pg_advisory_unlock(%s)",
                        (_ADVISORY_LOCK_KEY,),
                    )
                connection.commit()
        return tuple(applied)
