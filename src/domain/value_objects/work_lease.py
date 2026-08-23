"""Durable worker lease assigned while a run is actively processed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from domain.exceptions.errors import ValidationError


@dataclass(frozen=True)
class WorkLease:
    """Short-lived exclusive claim over one analysis run."""

    owner_id: str
    expires_at: datetime
    attempt: int
    application_version: str

    def __post_init__(self) -> None:
        """Require a worker identity, attempt count, and timezone-aware expiry."""
        if not self.owner_id.strip():
            raise ValidationError("lease owner_id must not be empty")
        if not self.application_version.strip():
            raise ValidationError("lease application_version must not be empty")
        if self.attempt < 1:
            raise ValidationError("lease attempt must be >= 1")
        if self.expires_at.tzinfo is None:
            raise ValidationError("lease expiry must be timezone-aware")

    def is_expired(self, now: datetime) -> bool:
        """Return True when the lease may be reclaimed."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return self.expires_at <= now
