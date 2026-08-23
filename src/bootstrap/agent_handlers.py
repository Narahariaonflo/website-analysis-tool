"""Compose specialised agent handlers for the composition root."""

from __future__ import annotations

from adapters.outbound.analysis.regex_html_analysis import RegexHtmlAnalysisAdapter
from adapters.outbound.analysis.regex_secret_scan import RegexSecretScanAdapter
from adapters.outbound.analysis.stub_axe import FixtureAxeAdapter
from application.agent_services.accessibility_agent import AccessibilityAgentService
from application.agent_services.broken_link_agent import BrokenLinkAgentService
from application.agent_services.cached_link_check import CachedLinkCheck
from application.agent_services.console_agent import ConsoleAgentService
from application.agent_services.html_agent import HtmlDocumentAgentService
from application.agent_services.latency_agent import LatencyAgentService
from application.agent_services.performance_agent import PerformanceAgentService
from application.agent_services.security_agent import SecurityAgentService
from application.agent_services.seo_agent import SeoAgentService
from application.policy_services.target_policy import TargetPolicyService
from application.security.sensitive_data_masker import SensitiveDataMasker
from adapters.outbound.network.http_link_check import HttpLinkCheckAdapter
from adapters.outbound.network.simple_header_probe import SimpleHeaderProbeAdapter
from config.settings import Settings
from domain.value_objects.enums import AgentKind
from ports.outbound.lighthouse import LighthousePort
from ports.outbound.logger import StructuredLoggerPort


def build_agent_handlers(
    target_policy: TargetPolicyService,
    header_probe: SimpleHeaderProbeAdapter,
    masker: SensitiveDataMasker,
    settings: Settings,
    lighthouse: LighthousePort,
    logger: StructuredLoggerPort,
) -> dict:
    """Compose specialised agent handlers."""
    secret_scan = RegexSecretScanAdapter(
        pattern_expressions=settings.secret_mask_patterns,
        mask_text=masker.mask_text,
    )
    return {
        AgentKind.SEO: SeoAgentService().execute,
        AgentKind.HTML: HtmlDocumentAgentService(RegexHtmlAnalysisAdapter()).execute,
        AgentKind.CONSOLE: ConsoleAgentService().execute,
        AgentKind.BROKEN_LINK: BrokenLinkAgentService(
            CachedLinkCheck(
                HttpLinkCheckAdapter(
                    target_policy=target_policy,
                    timeout_seconds=settings.http_probe_timeout_seconds,
                    max_redirects=5,
                ),
            ),
            logger=logger,
        ).execute,
        AgentKind.ACCESSIBILITY: AccessibilityAgentService(
            FixtureAxeAdapter(),
        ).execute,
        AgentKind.PERFORMANCE: PerformanceAgentService(
            lighthouse=lighthouse,
            thresholds=settings.performance_thresholds,
            psi_enabled=settings.psi_enabled,
        ).execute,
        AgentKind.LATENCY: LatencyAgentService(
            header_probe=header_probe,
            thresholds_ms=settings.latency_thresholds_ms,
        ).execute,
        AgentKind.SECURITY: SecurityAgentService(
            secret_scan=secret_scan,
            header_probe=header_probe,
            masker=masker,
        ).execute,
    }
