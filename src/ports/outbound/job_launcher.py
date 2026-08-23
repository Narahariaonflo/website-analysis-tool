"""Launch one isolated scan worker for a claimed run."""

from __future__ import annotations

from typing import Protocol


class JobLauncherPort(Protocol):
    """Start processing for one tenant/run after a durable claim."""

    def launch_scan(self, tenant_id: str, run_id: str, worker_id: str = "") -> str:
        """Start one scan worker and return a job identifier."""
