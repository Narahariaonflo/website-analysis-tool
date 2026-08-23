"""Explicit migration entrypoint. Production startup must not import this."""

from __future__ import annotations

import os

from adapters.outbound.postgres.migration_runner import PostgresMigrationRunner
from adapters.outbound.postgres.scan_repository import PostgresScanRepository


def main() -> None:
    """Apply pending PostgreSQL migrations using DATABASE_URL."""
    database_url = os.environ.get("DATABASE_URL", "")
    runner = PostgresMigrationRunner(
        database_url,
        connect=PostgresScanRepository._default_connect,
    )
    applied = runner.apply()
    print("applied:" + (",".join(applied) if applied else " none"))


if __name__ == "__main__":
    main()
