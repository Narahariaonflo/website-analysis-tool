"""Performance analysis via sampled Lighthouse measurements."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping, Optional
from application.performance_limitations import (
    AUDIT_FAILED_PREFIX,
    BUDGET_EXHAUSTED,
    NO_REPORTED_METRICS,
)
from application.agents.contracts import AgentResult, AgentTask
from application.agents.finding_factory import make_finding
from domain.value_objects.enums import (
    AgentTaskStatus,
    EvidenceKind,
    Severity,
)
from ports.outbound.cost_governor import CostGovernorPort
from ports.outbound.errors import OutboundOperationError
from ports.outbound.lighthouse import LighthousePort
from ports.outbound.psi import PsiPort


class PerformanceAgentService:
    """Create metric-backed performance findings from configured thresholds."""

    def __init__(
        self,
        lighthouse: LighthousePort,
        thresholds: Mapping[str, float],
        cost_governor: CostGovernorPort,
        psi: Optional[PsiPort] = None,
        psi_enabled: bool = False,
    ) -> None:
        """Store tool ports and threshold configuration."""
        self._lighthouse = lighthouse
        self._thresholds = dict(thresholds)
        self._cost_governor = cost_governor
        self._psi = psi
        self._psi_enabled = psi_enabled

    def execute(self, task: AgentTask) -> AgentResult:
        """Return performance findings or a scoped limitation warning."""
        started = datetime.now(timezone.utc)
        reservation_id = f"lighthouse:{task.task_id}"
        decision = self._cost_governor.reserve(
            run_id=task.run_id,
            reservation_id=reservation_id,
            amounts={"lighthouse_calls": 1.0},
        )
        warnings = []
        if not decision.allowed:
            warnings.append(BUDGET_EXHAUSTED)
            return self._succeeded(task, started, warnings=warnings)

        try:
            audit = self._lighthouse.run_audit(
                task.page_target.url,
                tenant_id=task.tenant_id,
                run_id=task.run_id,
                device_profile=task.scan_preferences.device_profile.value,
            )
        except OutboundOperationError as exc:
            self._cost_governor.reconcile(
                task.run_id,
                reservation_id,
                {"lighthouse_calls": 0.0},
            )
            warnings.append(f"{AUDIT_FAILED_PREFIX}{exc.code}:{task.page_target.url}")
            return self._succeeded(task, started, warnings=warnings)

        self._cost_governor.reconcile(
            task.run_id,
            reservation_id,
            {"lighthouse_calls": 1.0},
        )

        if not audit.metrics:
            warnings.append(NO_REPORTED_METRICS)
        findings = []
        for metric, threshold in self._thresholds.items():
            value = audit.metrics.get(metric)
            if value is None or value <= threshold:
                continue
            findings.append(
                make_finding(
                    category="performance",
                    severity=Severity.HIGH,
                    title=f"Performance threshold exceeded: {metric}",
                    description=f"{metric} exceeded the configured threshold.",
                    page_url=task.page_target.url,
                    summary=f"{metric}={value} threshold={threshold}",
                    kind=EvidenceKind.METRIC,
                    signal=metric,
                    artifact_ref=audit.artifact_ref,
                ),
            )
        artifacts = ((audit.artifact_ref,) if audit.artifact_ref else ())
        if self._psi_enabled and self._psi is not None:
            psi_result = self._psi.fetch(task.page_target.url)
            if psi_result.artifact_ref:
                artifacts = artifacts + (psi_result.artifact_ref,)
        elif not self._psi_enabled:
            warnings.append("PSI_DISABLED_BY_DEFAULT")
        return self._succeeded(
            task,
            started,
            findings=tuple(findings),
            artifacts=artifacts,
            warnings=tuple(warnings),
        )

    def _succeeded(
        self,
        task: AgentTask,
        started: datetime,
        *,
        findings=(),
        artifacts=(),
        warnings=(),
    ) -> AgentResult:
        return AgentResult(
            task_id=task.task_id,
            run_id=task.run_id,
            agent_name=task.agent_name,
            page_url=task.page_target.url,
            status=AgentTaskStatus.SUCCEEDED,
            findings=findings,
            artifacts=artifacts,
            warnings=tuple(warnings),
            started_at=started,
            finished_at=datetime.now(timezone.utc),
        )