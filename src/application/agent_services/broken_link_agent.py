"""Broken-link analysis using the link-check port."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, Tuple
from urllib.parse import urlsplit

from application.agent_services.cached_link_check import normalize_link_target
from application.agent_services.link_issue import classify_link_result
from application.agents.contracts import AgentResult, AgentTask
from application.agents.finding_factory import make_finding
from domain.entities.analysis_run import Finding
from domain.value_objects.enums import AgentTaskStatus, EvidenceKind, Severity
from ports.outbound.link_check import LinkCheckPort
from ports.outbound.logger import StructuredLoggerPort


class BrokenLinkAgentService:
    """Check discovered links under external-link preference controls."""

    def __init__(
        self,
        link_check: LinkCheckPort,
        logger: Optional[StructuredLoggerPort] = None,
    ) -> None:
        """Store the link checker and optional stats logger."""
        self._link_check = link_check
        self._logger = logger

    def execute(self, task: AgentTask) -> AgentResult:
        """Return classified link findings for in-scope links."""
        started = datetime.now(timezone.utc)
        if task.page_evidence is None:
            raise ValueError("Broken-link agent requires page evidence")
        warnings = []
        findings = [
            _malformed_link_finding(task.page_target.url, href)
            for href in task.page_evidence.malformed_links
        ]
        origin = self._origin(task.page_target.url)
        for target in task.page_evidence.discovered_links:
            if self._origin(target) != origin:
                if not task.scan_preferences.check_external_links:
                    warnings.append("EXTERNAL_LINK_VALIDATION_DISABLED")
                    continue
            result = self._link_check.check(task.page_target.url, target)
            issue = classify_link_result(result)
            if issue is not None:
                findings.append(
                    make_finding(
                        category="broken_link",
                        severity=issue.severity,
                        title=issue.title,
                        description=issue.description,
                        page_url=task.page_target.url,
                        summary=(
                            f"source={result.source_url} target={result.target_url} "
                            f"status={result.status_code} class={issue.classification} "
                            f"method={result.probe_method}"
                        ),
                        kind=EvidenceKind.RESPONSE,
                        signal=issue.signal,
                        locator=normalize_link_target(result.target_url),
                    ),
                )
            elif len(result.redirect_chain) > 1:
                findings.append(
                    make_finding(
                        category="broken_link",
                        severity=Severity.LOW,
                        title="Redirect chain detected",
                        description="A linked URL resolves through multiple redirects.",
                        page_url=task.page_target.url,
                        summary=(
                            f"target={result.target_url} "
                            f"redirects={len(result.redirect_chain)}"
                        ),
                        kind=EvidenceKind.RESPONSE,
                        signal="redirect_chain",
                        locator=normalize_link_target(result.target_url),
                    ),
                )
        self._log_cache_stats(task)
        return AgentResult(
            task_id=task.task_id,
            run_id=task.run_id,
            agent_name=task.agent_name,
            page_url=task.page_target.url,
            status=AgentTaskStatus.SUCCEEDED,
            findings=tuple(findings),
            warnings=tuple(sorted(set(warnings))),
            started_at=started,
            finished_at=datetime.now(timezone.utc),
        )

    def _log_cache_stats(self, task: AgentTask) -> None:
        """Emit cumulative hit/miss counts when the checker exposes them."""
        if self._logger is None:
            return
        snapshot = getattr(self._link_check, "snapshot", None)
        if not callable(snapshot):
            return
        hits, misses = snapshot()
        self._logger.info(
            "broken_link.cache_stats",
            {
                "tenant_id": task.tenant_id,
                "scan_run_id": task.run_id,
                "page_url": task.page_target.url,
                "cache_hits": hits,
                "cache_misses": misses,
            },
        )

    @staticmethod
    def _origin(url: str) -> Tuple[str, str, int]:
        """Return normalized scheme/host/port identity."""
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        return (
            scheme,
            (parts.hostname or "").lower(),
            parts.port or (443 if scheme == "https" else 80),
        )


def _malformed_link_finding(page_url: str, href: str) -> Finding:
    """Report an href that cannot be turned into a URL, so was never requested."""
    return make_finding(
        category="broken_link",
        severity=Severity.LOW,
        title="Malformed link",
        description="A link on the page is not a valid URL, so it was not checked.",
        page_url=page_url,
        summary=f"source={page_url} href={href} class=malformed",
        kind=EvidenceKind.DOM,
        signal="malformed_link",
        locator=href,
    )
