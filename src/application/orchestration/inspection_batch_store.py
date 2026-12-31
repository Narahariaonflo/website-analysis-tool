"""Persist inspection-batch pointers and artifacts."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import List

from domain.entities.analysis_run import AnalysisRun
from domain.entities.inspection_batch import InspectionBatch, slice_page_urls
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.report_renderer import ReportRendererPort
from ports.outbound.repository import ScanRepositoryPort


def load_batches(run: AnalysisRun) -> List[InspectionBatch]:
    """Read batch pointers from run summary."""
    raw = run.summary.get("inspection_batches") or []
    return [InspectionBatch.from_record(item) for item in raw]


def write_batches(run: AnalysisRun, batches: List[InspectionBatch]) -> None:
    """Persist batch pointers only (URLs and artifact refs)."""
    run.summary = {
        **run.summary,
        "inspection_batches": [item.to_record() for item in batches],
    }


def set_progress(
    run: AnalysisRun,
    batches: List[InspectionBatch],
    current_batch: int,
    phase: str,
) -> None:
    """Update operator-visible batch counters."""
    completed = sum(1 for item in batches if item.state == "COMPLETED")
    run.summary = {
        **run.summary,
        "current_batch": current_batch,
        "batches_completed": completed,
        "batches_total": len(batches),
        "aggregation_phase": phase,
    }


def ensure_batches(
    run: AnalysisRun,
    repository: ScanRepositoryPort,
    batch_size: int,
) -> List[InspectionBatch]:
    """Create batch pointers once after planning."""
    existing = load_batches(run)
    if existing:
        return existing
    urls = tuple(page.url for page in run.pages)
    batches = list(slice_page_urls(urls, batch_size))
    if not batches:
        batches = [InspectionBatch(batch_index=1, page_urls=())]
    write_batches(run, batches)
    set_progress(run, batches, 1, "idle")
    repository.save_run(run)
    return batches


def persist_batch_artifact(
    run: AnalysisRun,
    batch: InspectionBatch,
    outcome,
    artifact_store: ArtifactStorePort,
    report_renderer: ReportRendererPort,
) -> None:
    """Write batch JSON and Markdown without putting DOM in save_run."""
    relative = (
        f"{run.tenant_id}/{run.run_id}/batch-{batch.batch_index}"
        f"-attempt-{batch.attempt}.json"
    )
    body = json.dumps(outcome.payload, separators=(",", ":")).encode("utf-8")
    batch.storage_ref = artifact_store.save_bytes(relative, body)
    batch.checksum = sha256(body).hexdigest()
    md_run = AnalysisRun(
        tenant_id=run.tenant_id,
        target_url=run.target_url,
        preferences=run.preferences,
        run_id=run.run_id,
        state=run.state,
    )
    md_run.pages = [page for page in run.pages if page.url in set(batch.page_urls)]
    md_run.findings = list(outcome.findings)
    md_run.summary = {
        "limitations": outcome.limitations,
        "narrative": f"Batch {batch.batch_index} inspection.",
    }
    artifact_store.save_text(
        f"{run.tenant_id}/{run.run_id}/batch-{batch.batch_index}-attempt-{batch.attempt}.md",
        report_renderer.render_markdown(md_run),
    )
