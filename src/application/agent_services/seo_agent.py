"""SEO analysis against shared page evidence."""

from __future__ import annotations

from datetime import datetime, timezone

from application.agent_services.seo_checks import collect_seo_findings
from application.agents.contracts import AgentResult, AgentTask, PageEvidenceRef
from domain.value_objects.enums import AgentTaskStatus


class SeoAgentService:
    """Detect metadata and discoverability signals from DOM evidence."""

    def execute(self, task: AgentTask) -> AgentResult:
        """Return evidence-backed SEO findings for one page."""
        started = datetime.now(timezone.utc)
        evidence = self._require_evidence(task)
        findings = collect_seo_findings(task.page_target.url, evidence)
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
        """Require shared page evidence for SEO analysis."""
        if task.page_evidence is None:
            raise ValueError("SEO agent requires page evidence")
        return task.page_evidence