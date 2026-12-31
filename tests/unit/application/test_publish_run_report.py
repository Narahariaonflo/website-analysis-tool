"""Tests for report publication terminal state and coverage."""

from adapters.outbound.filesystem.report_renderer import SimpleReportRenderer
from application.agents.finding_factory import make_finding
from application.use_cases.publish_run_report import PublishRunReport
from domain.entities.analysis_run import AnalysisRun, PageTarget
from domain.entities.inspection_batch import InspectionBatch
from domain.value_objects.enums import EvidenceKind, RunState, Severity
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from tests.support.recording_logger import RecordingLogger


class FakeRepo:
    def __init__(self, run: AnalysisRun) -> None:
        self.run = run

    def get_run(self, tenant_id: str, run_id: str):
        return self.run

    def save_run(self, run: AnalysisRun) -> None:
        self.run = run


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def save_bytes(self, relative_path: str, content: bytes) -> str:
        self.objects[relative_path] = content
        return f"mem://{relative_path}"

    def save_text(self, relative_path: str, content: str) -> str:
        return self.save_bytes(relative_path, content.encode("utf-8"))

    def read_reference(self, storage_ref: str) -> bytes:
        return self.objects[storage_ref.replace("mem://", "", 1)]


def test_published_report_uses_completed_not_rendering() -> None:
    """HTML/Markdown must record COMPLETED, never RENDERING."""
    finding = make_finding(
        category="seo",
        severity=Severity.LOW,
        title="Missing title",
        description="missing",
        page_url="https://example.com/",
        summary="no title",
        kind=EvidenceKind.DOM,
        signal="missing_title",
    )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(1, 0),
        state=RunState.AGGREGATING,
    )
    run.pages = [PageTarget("https://example.com/", 0)]
    run.findings = [finding]
    run.coverage = CoverageStats(
        pages_discovered=1,
        pages_eligible=1,
        pages_planned=1,
        pages_scanned=1,
    )
    run.summary = {
        "inspection_batches": [
            InspectionBatch(
                batch_index=1,
                page_urls=("https://example.com/",),
                state="COMPLETED",
                timing={"pages_completed": 1, "pages_failed": 0},
            ).to_record(),
        ],
        "batches_completed": 1,
        "batches_total": 1,
        "agent_task_progress": {
            "planned": 8,
            "completed": 8,
            "failed": 0,
            "skipped": 0,
        },
        "affected_urls_by_fingerprint": {finding.fingerprint: ["https://example.com/"]},
    }
    repo = FakeRepo(run)
    store = MemoryStore()
    PublishRunReport(
        repository=repo,
        artifact_store=store,
        report_renderer=SimpleReportRenderer(5),
        logger=RecordingLogger(),
        report_retention_days=7,
        page_analysis_batch_size=20,
    ).execute("tenant-a", run.run_id)
    html = next(value for key, value in store.objects.items() if key.endswith(".html"))
    markdown = next(value for key, value in store.objects.items() if key.endswith(".md"))
    assert repo.run.state is RunState.COMPLETED
    assert b"State: COMPLETED" in html
    assert b"RENDERING" not in html
    assert "State: `COMPLETED`" in markdown.decode("utf-8")
    assert b"Scan Coverage / Statistics" in html
    assert b"Batch 1: 1/1" in html
    assert repo.run.summary["report_state"] == "COMPLETED"
    assert repo.run.summary["aggregation_phase"] == "complete"
    assert "Full evidence remains in HTML details and JSON preview" in markdown.decode(
        "utf-8",
    )
    assert b"Site agent tasks vs current batch" in html
