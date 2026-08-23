"""In-memory structured logger for correlation assertions."""

from __future__ import annotations

from typing import List, Mapping, Optional


class RecordingLogger:
    """Capture structured events without writing secrets to disk."""

    def __init__(self) -> None:
        """Initialize record storage."""
        self.records: List[dict[str, object]] = []

    def debug(
        self,
        event: str,
        context: Optional[Mapping[str, object]] = None,
    ) -> None:
        """Record a debug event."""
        self._store(event, context)

    def info(
        self,
        event: str,
        context: Optional[Mapping[str, object]] = None,
    ) -> None:
        """Record an info event."""
        self._store(event, context)

    def warning(
        self,
        event: str,
        context: Optional[Mapping[str, object]] = None,
    ) -> None:
        """Record a warning event."""
        self._store(event, context)

    def error(
        self,
        event: str,
        context: Optional[Mapping[str, object]] = None,
    ) -> None:
        """Record an error event."""
        self._store(event, context)

    def events_named(self, event: str) -> List[dict[str, object]]:
        """Return captured records for one event name."""
        return [item for item in self.records if item.get("event") == event]

    def _store(
        self,
        event: str,
        context: Optional[Mapping[str, object]],
    ) -> None:
        """Append one sanitized-by-caller record."""
        payload = {"event": event, **dict(context or {})}
        self.records.append(payload)
