"""In-process scan-job launcher for local/test dispatch."""

from __future__ import annotations

from application.use_cases.process_analysis_run import ProcessAnalysisRun


class InlineJobLauncher:
    """Execute one claimed run in the current process."""

    def __init__(self, process_analysis_run: ProcessAnalysisRun) -> None:
        """Store the processing use case."""
        self._process = process_analysis_run

    def launch_scan(
        self,
        tenant_id: str,
        run_id: str,
        worker_id: str = "",
    ) -> str:
        """Process the run synchronously and return the run id as job id."""
        del worker_id
        self._process.execute(tenant_id, run_id)
        return run_id
