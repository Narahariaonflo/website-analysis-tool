"""Site-wide batch merge keeps every completed batch's findings."""

from __future__ import annotations

import json

from application.agents.finding_factory import make_finding
from application.orchestration.finding_aggregation import FindingAggregationService
from application.services.assistive_narrative import AssistiveNarrativeService
from application.use_cases.aggregate_inspection_batches import AggregateInspectionBatches
from domain.entities.analysis_run import AnalysisRun
from domain.entities.analysis_run_record import finding_to_record
from domain.entities.inspection_batch import InspectionBatch
from domain.value_objects.enums import EvidenceKind, RunState, Severity
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl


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


def test_site_merge_includes_findings_from_all_completed_batches() -> None:
    """Distinct fingerprints from later batches must appear in the final set."""
    store = MemoryStore()
    first = make_finding(
        category="seo",
        severity=Severity.LOW,
        title="Batch one",
        description="one",
        page_url="https://example.com/a",
        summary="a",
        kind=EvidenceKind.DOM,
        signal="batch_one",
    )
    second = make_finding(
        category="html",
        severity=Severity.LOW,
        title="Batch two",
        description="two",
        page_url="https://example.com/b",
        summary="b",
        kind=EvidenceKind.DOM,
        signal="batch_two",
    )
    batches = []
    for index, finding in enumerate((first, second), start=1):
        ref = store.save_bytes(
            f"batch-{index}.json",
            json.dumps({"findings": [finding_to_record(finding)]}).encode("utf-8"),
        )
        batches.append(
            InspectionBatch(
                batch_index=index,
                page_urls=(finding.evidence[0].page_url,),
                state="COMPLETED",
                storage_ref=ref,
                timing={"pages_completed": 1, "pages_failed": 0},
            ),
        )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(2, 0),
        state=RunState.RUNNING,
        coverage=CoverageStats(
            pages_discovered=2,
            pages_eligible=2,
            pages_planned=2,
            pages_scanned=2,
        ),
    )
    AggregateInspectionBatches(
        artifact_store=store,
        finding_aggregation=FindingAggregationService(),
        narrative=AssistiveNarrativeService(),
    ).execute(run, batches, [])
    titles = {item.title for item in run.findings}
    assert titles == {"Batch one", "Batch two"}
    assert len(run.summary["affected_urls_by_fingerprint"]) == 2


def test_site_merge_includes_findings_from_five_completed_batches() -> None:
    """Every completed 20-page batch artifact must reach the final set."""
    store = MemoryStore()
    batches = []
    for index in range(1, 6):
        finding = make_finding(
            category="seo",
            severity=Severity.LOW,
            title=f"Batch {index}",
            description=str(index),
            page_url=f"https://example.com/p{index}",
            summary=f"batch-{index}",
            kind=EvidenceKind.DOM,
            signal=f"batch_{index}",
        )
        ref = store.save_bytes(
            f"batch-{index}.json",
            json.dumps({"findings": [finding_to_record(finding)]}).encode("utf-8"),
        )
        batches.append(
            InspectionBatch(
                batch_index=index,
                page_urls=(finding.evidence[0].page_url,),
                state="COMPLETED",
                storage_ref=ref,
                timing={"pages_completed": 20, "pages_failed": 0},
            ),
        )
    run = AnalysisRun(
        tenant_id="tenant-a",
        target_url=TargetUrl("https://example.com"),
        preferences=ScanPreferences(100, 0),
        state=RunState.RUNNING,
        coverage=CoverageStats(
            pages_discovered=100,
            pages_eligible=100,
            pages_planned=100,
            pages_scanned=100,
        ),
    )
    AggregateInspectionBatches(
        artifact_store=store,
        finding_aggregation=FindingAggregationService(),
        narrative=AssistiveNarrativeService(),
    ).execute(run, batches, [])
    assert {item.title for item in run.findings} == {
        "Batch 1",
        "Batch 2",
        "Batch 3",
        "Batch 4",
        "Batch 5",
    }
    assert sum(len(item.evidence) for item in run.findings) == 5
