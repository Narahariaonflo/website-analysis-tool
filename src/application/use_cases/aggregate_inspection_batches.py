"""Merge completed inspection-batch artifacts into run findings."""

from __future__ import annotations

import json
from typing import List

from application.orchestration.finding_aggregation import (
    FindingAggregationService,
    classify_finding_scopes,
)
from application.services.assistive_narrative import AssistiveNarrativeService
from domain.entities.analysis_run import AnalysisRun, Finding
from domain.entities.analysis_run_record import finding_from_record
from domain.entities.inspection_batch import COMPLETED, InspectionBatch
from domain.exceptions.errors import ValidationError
from ports.outbound.artifact_store import ArtifactStorePort


class AggregateInspectionBatches:
    """Load completed batch JSON and fingerprint-merge findings."""

    def __init__(
        self,
        artifact_store: ArtifactStorePort,
        finding_aggregation: FindingAggregationService,
        narrative: AssistiveNarrativeService,
    ) -> None:
        """Store merge dependencies."""
        self._artifact_store = artifact_store
        self._aggregation = finding_aggregation
        self._narrative = narrative

    def execute(
        self,
        run: AnalysisRun,
        batches: List[InspectionBatch],
        extra_limitations: List[str],
    ) -> None:
        """Replace run findings with the merged site-wide set."""
        findings: List[Finding] = []
        limitations: List[str] = list(extra_limitations)
        failures: List[str] = []
        for batch in batches:
            if batch.state != COMPLETED or not batch.storage_ref:
                if batch.state != COMPLETED:
                    limitations.append(f"BATCH_FAILED:{batch.batch_index}")
                continue
            payload = json.loads(
                self._artifact_store.read_reference(batch.storage_ref).decode("utf-8"),
            )
            findings.extend(
                finding_from_record(item) for item in payload.get("findings", [])
            )
            limitations.extend(str(item) for item in payload.get("limitations", []))
            failures.extend(str(item) for item in payload.get("agent_failures", []))
        if not findings and not any(batch.state == COMPLETED for batch in batches):
            raise ValidationError("no completed inspection batches to aggregate")
        synthetic = [
            _finding_as_result(finding) for finding in findings
        ]
        aggregated = self._aggregation.aggregate(synthetic)
        run.findings = list(aggregated.findings)
        all_limitations = sorted(set(limitations) | set(aggregated.limitations))
        scopes = classify_finding_scopes(
            aggregated.affected_urls,
            run.coverage.pages_scanned,
        )
        run.summary = {
            **run.summary,
            "limitations": all_limitations,
            "agent_failures": sorted(set(failures) | set(aggregated.agent_failures)),
            "affected_urls_by_fingerprint": {
                key: list(urls) for key, urls in aggregated.affected_urls.items()
            },
            "finding_scopes": scopes,
            "aggregation_phase": "merging",
            "narrative": self._narrative.compose(aggregated.findings, all_limitations),
        }


def _finding_as_result(finding: Finding):
    """Wrap a persisted finding as an agent result for reuse of aggregate()."""
    from datetime import datetime, timezone

    from application.agents.contracts import AgentResult
    from domain.value_objects.enums import AgentKind, AgentTaskStatus

    now = datetime.now(timezone.utc)
    return AgentResult(
        task_id=finding.finding_id,
        run_id="batch-merge",
        agent_name=AgentKind.SEO,
        page_url=finding.evidence[0].page_url,
        status=AgentTaskStatus.SUCCEEDED,
        findings=(finding,),
        started_at=now,
        finished_at=now,
    )
