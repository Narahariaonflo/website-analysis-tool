"""Unit tests for tolerant analysis-run timestamp parsing."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from domain.entities.analysis_run_record import parse_iso_datetime, run_from_record
from domain.value_objects.work_lease import WorkLease


def test_parse_iso_datetime_accepts_five_fractional_digits() -> None:
    """Postgres timestamps with 5 fractional digits must not crash claim."""
    parsed = parse_iso_datetime("2026-08-20T12:28:40.72397+00:00")
    assert parsed == datetime(2026, 8, 20, 12, 28, 40, 723970, tzinfo=timezone.utc)


def test_parse_iso_datetime_accepts_zulu() -> None:
    """Z suffixes are treated as UTC."""
    parsed = parse_iso_datetime("2026-08-20T12:28:40Z")
    assert parsed.tzinfo is not None


def test_parse_iso_datetime_rejects_garbage() -> None:
    """Unreadable values still raise so callers can skip the record."""
    with pytest.raises(ValueError):
        parse_iso_datetime("not-a-timestamp")


def test_run_from_record_loads_five_digit_lease_expiry() -> None:
    """A lease with a 5-digit fraction remains usable."""
    payload = {
        "run_id": "run-a",
        "tenant_id": "tenant-a",
        "target_url": "https://example.com",
        "preferences": {"max_pages": 1, "max_depth": 0},
        "state": "ACCEPTED",
        "created_at": "2026-08-20T12:27:39.026722+00:00",
        "updated_at": "2026-08-20T12:27:39.026722+00:00",
        "pages": [],
        "findings": [],
        "artifacts": [],
        "summary": {},
        "coverage": {},
        "lease": {
            "owner_id": "worker-a",
            "expires_at": "2026-08-20T12:28:40.72397+00:00",
            "attempt": 1,
            "application_version": "0.1.0",
        },
    }
    run = run_from_record(payload)
    assert isinstance(run.lease, WorkLease)
    assert run.lease.owner_id == "worker-a"


def test_unreadable_lease_is_dropped_not_raised() -> None:
    """A garbage lease field must not abort deserialization of the run."""
    payload = {
        "run_id": "run-a",
        "tenant_id": "tenant-a",
        "target_url": "https://example.com",
        "preferences": {"max_pages": 1, "max_depth": 0},
        "state": "ACCEPTED",
        "created_at": "2026-08-20T12:27:39+00:00",
        "updated_at": "2026-08-20T12:27:39+00:00",
        "pages": [],
        "findings": [],
        "artifacts": [],
        "summary": {},
        "coverage": {},
        "lease": {
            "owner_id": "worker-a",
            "expires_at": "not-a-date",
            "attempt": 1,
            "application_version": "0.1.0",
        },
    }
    run = run_from_record(payload)
    assert run.lease is None
