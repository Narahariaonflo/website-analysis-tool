"""A failed header probe must not cost the findings the page already produced."""

from __future__ import annotations

from application.agent_services.security_agent import SecurityAgentService
from application.agents.contracts import AgentTask, PageEvidenceRef
from application.orchestration.finding_aggregation import FindingAggregationService
from application.security.sensitive_data_masker import SensitiveDataMasker
from domain.entities.analysis_run import PageTarget
from domain.value_objects.enums import AgentKind, AgentTaskStatus
from domain.value_objects.scan import ScanPreferences
from ports.outbound.errors import OutboundOperationError
from ports.outbound.results import SecretScanResult


_PAGE = "https://example.com/"


class OneSecretScan:
    """Report one already-masked match."""

    def scan(self, page_url: str, content: str) -> SecretScanResult:
        """Return a fixed masked match."""
        return SecretScanResult(page_url=page_url, masked_matches=("key=***",))


class CutHeaderProbe:
    """Fail as the adapter does when its deadline passes."""

    def probe(self, url: str) -> object:
        """Raise the classified probe failure."""
        raise OutboundOperationError("HEADER_PROBE_FAILED", True)


def test_dom_and_secret_findings_survive_a_cut_header_probe() -> None:
    """Header checks are reported as failed; nothing else is thrown away."""
    agent = SecurityAgentService(
        secret_scan=OneSecretScan(),
        header_probe=CutHeaderProbe(),
        masker=SensitiveDataMasker(()),
    )

    result = agent.execute(
        AgentTask(
            run_id="run-a",
            tenant_id="tenant-a",
            agent_name=AgentKind.SECURITY,
            page_target=PageTarget(url=_PAGE, depth=0),
            scan_preferences=ScanPreferences(1, 0),
            page_evidence=PageEvidenceRef(_PAGE, '<img src="http://a.example/x">'),
        ),
    )
    aggregated = FindingAggregationService().aggregate((result,))

    assert result.status is AgentTaskStatus.FAILED
    assert (result.failure.code, result.failure.retryable) == (
        "HEADER_PROBE_FAILED",
        True,
    )
    assert {finding.title for finding in aggregated.findings} == {
        "Mixed content detected",
        "Client-side secret pattern detected",
    }
    assert len(aggregated.agent_failures) == 1
