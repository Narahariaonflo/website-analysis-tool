"""Inspection-batch child records for a site-wide analysis run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Tuple


COMPLETED = "COMPLETED"
FAILED = "FAILED"
PENDING = "PENDING"
RUNNING = "RUNNING"


@dataclass
class InspectionBatch:
    """One persisted slice of planned pages inside a run."""

    batch_index: int
    page_urls: Tuple[str, ...]
    state: str = PENDING
    storage_ref: Optional[str] = None
    checksum: str = ""
    attempt: int = 0
    limitations: Tuple[str, ...] = ()
    timing: dict[str, Any] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        """Serialize pointers for the run JSON blob (no DOM)."""
        return {
            "batch_index": self.batch_index,
            "page_urls": list(self.page_urls),
            "state": self.state,
            "storage_ref": self.storage_ref,
            "checksum": self.checksum,
            "attempt": self.attempt,
            "limitations": list(self.limitations),
            "timing": dict(self.timing),
        }

    @classmethod
    def from_record(cls, payload: dict[str, Any]) -> "InspectionBatch":
        """Rebuild a batch pointer from persisted summary data."""
        return cls(
            batch_index=int(payload["batch_index"]),
            page_urls=tuple(str(url) for url in payload.get("page_urls", ())),
            state=str(payload.get("state", PENDING)),
            storage_ref=payload.get("storage_ref"),
            checksum=str(payload.get("checksum", "")),
            attempt=int(payload.get("attempt", 0)),
            limitations=tuple(str(item) for item in payload.get("limitations", ())),
            timing=dict(payload.get("timing") or {}),
        )


def slice_page_urls(urls: Tuple[str, ...], batch_size: int) -> Tuple[InspectionBatch, ...]:
    """Split planned URLs into 1-based inspection batches."""
    size = max(int(batch_size), 1)
    batches = []
    index = 1
    for start in range(0, len(urls), size):
        chunk = urls[start : start + size]
        batches.append(InspectionBatch(batch_index=index, page_urls=chunk))
        index += 1
    return tuple(batches)


def next_incomplete(batches: Tuple[InspectionBatch, ...]) -> Optional[InspectionBatch]:
    """Return the first batch that is not COMPLETED."""
    for batch in batches:
        if batch.state != COMPLETED:
            return batch
    return None
