"""Content, trust, and conversion heuristics from shared page evidence."""

from __future__ import annotations

from datetime import datetime, timezone

from application.agent_services.content_trust_conversion_checks import (
    collect_content_trust_conversion_findings,
)
from application.agent_services.visual_layout_heuristic_checks import (
    collect_visual_layout_findings,
)
from application.agents.contracts import AgentResult, AgentTask, PageEvidenceRef
from domain.value_objects.enums import AgentTaskStatus


class HeuristicsAgentService:
    """Emit deterministic heuristic observations (not reproduced defects)."""

    def execute(self, task: AgentTask) -> AgentResult:
        """Return content, trust, and conversion observations for one page."""
        started = datetime.now(timezone.utc)
        evidence = self._require_evidence(task)
        findings = (
            *collect_content_trust_conversion_findings(
                task.page_target.url,
                evidence,
            ),
            *collect_visual_layout_findings(task.page_target.url, evidence),
        )
        return AgentResult(
            task_id=task.task_id,
            run_id=task.run_id,
            agent_name=task.agent_name,
            page_url=task.page_target.url,
            status=AgentTaskStatus.SUCCEEDED,
            findings=findings,
            started_at=started,
            finished_at=datetime.now(timezone.utc),
        )

    @staticmethod
    def _require_evidence(task: AgentTask) -> PageEvidenceRef:
        if task.page_evidence is None:
            raise ValueError("Heuristics agent requires page evidence")
        return task.page_evidence