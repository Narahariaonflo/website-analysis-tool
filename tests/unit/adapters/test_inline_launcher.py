"""Inline job launcher tests."""

from __future__ import annotations

from adapters.inbound.jobs.inline_launcher import InlineJobLauncher


class FakeProcess:
    """Record one process invocation."""

    def __init__(self) -> None:
        self.called = None

    def execute(self, tenant_id: str, run_id: str) -> None:
        self.called = (tenant_id, run_id)


def test_inline_launcher_processes_the_claimed_run() -> None:
    """Local dispatch executes the worker in-process."""
    process = FakeProcess()
    launcher = InlineJobLauncher(process)

    job_id = launcher.launch_scan("tenant-a", "run-1")

    assert job_id == "run-1"
    assert process.called == ("tenant-a", "run-1")
