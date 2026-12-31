"""Dependency injection container."""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Optional, Tuple

from adapters.inbound.jobs.inline_launcher import InlineJobLauncher
from adapters.inbound.jobs.threaded_launcher import ThreadedJobLauncher
from adapters.outbound.analysis.axe_core_scanner import AxeCoreScanner
from adapters.outbound.analysis.lighthouse_cli import LighthouseCliAdapter
from adapters.outbound.browser.playwright_browser import PlaywrightBrowserAdapter
from adapters.outbound.filesystem.artifact_store import FilesystemArtifactStore
from adapters.outbound.filesystem.report_renderer import SimpleReportRenderer
from adapters.outbound.network.html_link_discovery import HtmlLinkDiscovery
from adapters.outbound.network.socket_dns_resolver import SocketDnsResolver
from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from adapters.outbound.observability.structured_logger import JsonStructuredLogger
from adapters.outbound.postgres.scan_repository import PostgresScanRepository
from adapters.outbound.s3.artifact_store import S3ArtifactStore
from adapters.outbound.sqlite.scan_repository import SqliteScanRepository
from application.agent_services.cached_link_check import CachedLinkCheck
from application.evidence.browser_evidence_collector import BrowserEvidenceCollector
from application.limit_services.cost_governor import InMemoryCostGovernor
from application.orchestration.agent_execution_coordinator import (
    AgentExecutionCoordinator,
)
from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.crawl_planner import CrawlPlannerService
from application.orchestration.discovery_batch_processor import (
    DiscoveryBatchProcessor,
)
from application.orchestration.finding_aggregation import FindingAggregationService
from application.policy_services.planning_dns_resolver import PlanningDnsResolver
from application.security.sensitive_data_masker import SensitiveDataMasker
from application.services.assistive_narrative import AssistiveNarrativeService
from application.use_cases.aggregate_inspection_batches import AggregateInspectionBatches
from application.use_cases.dispatch_queued_runs import DispatchQueuedRuns
from application.use_cases.expire_retained_data import ExpireRetainedData
from application.use_cases.get_run_status import GetRunStatus
from application.use_cases.plan_analysis_run import PlanAnalysisRun
from application.use_cases.process_analysis_run import ProcessAnalysisRun
from application.use_cases.process_inspection_batch import ProcessInspectionBatch
from application.use_cases.publish_run_report import PublishRunReport
from application.use_cases.run_scan_worker import RunScanWorker
from application.use_cases.start_analysis_run import StartAnalysisRun
from application.use_cases.validate_analysis_run import ValidateAnalysisRun
from bootstrap.agent_handlers import build_agent_handlers
from bootstrap.outbound_network import build_outbound_network
from bootstrap.site_discovery import build_site_discovery
from bootstrap.target_policy import build_target_policy
from config.environment import EXTERNAL_PERSISTENCE_ENVIRONMENTS, LOCAL_ENVIRONMENTS
from config.settings import Settings
from domain.exceptions.errors import ValidationError
from domain.value_objects.operational import RetryPolicy
from ports.outbound.artifact_store import ArtifactStorePort
from ports.outbound.browser import BrowserPort
from ports.outbound.dns_resolver import DnsResolverPort
from ports.outbound.lighthouse import LighthousePort
from ports.outbound.logger import StructuredLoggerPort
from ports.outbound.metrics import MetricsPort
from ports.outbound.repository import ScanRepositoryPort


@dataclass
class Container:
    """Assemble application dependencies."""

    settings: Settings
    repository: ScanRepositoryPort
    start_analysis_run: StartAnalysisRun
    validate_analysis_run: ValidateAnalysisRun
    plan_analysis_run: PlanAnalysisRun
    get_run_status: GetRunStatus
    publish_run_report: PublishRunReport
    browser_evidence_collector: BrowserEvidenceCollector
    agent_execution_coordinator: AgentExecutionCoordinator
    process_analysis_run: ProcessAnalysisRun
    dispatch_queued_runs: DispatchQueuedRuns
    run_scan_worker: RunScanWorker
    expire_retained_data: ExpireRetainedData
    metrics: MetricsPort
    logger: StructuredLoggerPort
    artifact_store: ArtifactStorePort

    @classmethod
    def build(
        cls,
        resolver: Optional[DnsResolverPort] = None,
        browser: Optional[BrowserPort] = None,
        lighthouse: Optional[LighthousePort] = None,
        metrics: Optional[MetricsPort] = None,
        logger: Optional[StructuredLoggerPort] = None,
        cost_governor: Optional[InMemoryCostGovernor] = None,
    ) -> "Container":
        """Build the full dependency graph."""
        settings = Settings.from_env()
        logger = logger or JsonStructuredLogger(settings.app_name, settings.log_level)
        metrics = metrics or InMemoryMetricsAdapter(settings.runtime_environment)
        repository, artifact_store = cls._build_persistence(settings, logger)
        dns_resolver = resolver or SocketDnsResolver()
        target_policy = build_target_policy(settings, dns_resolver)
        cost_governor = cost_governor or InMemoryCostGovernor(
            max_pages=settings.max_pages_ceiling,
            max_depth=settings.max_depth_ceiling,
            resource_limits=settings.resource_limits,
            policy_version=settings.guardrail_policy_version,
        )
        candidate_sanitizer = CandidateUrlSanitizer(
            non_document_extensions=settings.non_document_url_extensions,
            non_document_query_parameters=settings.non_document_query_parameters,
        )
        crawl_planner = CrawlPlannerService(
            target_policy=target_policy,
            max_discovered_urls=settings.max_discovered_urls,
            denied_path_prefixes=settings.denied_path_prefixes,
            tracking_query_parameters=settings.tracking_query_parameters,
            candidate_sanitizer=candidate_sanitizer,
        )
        network = build_outbound_network(settings, target_policy, logger)
        masker = SensitiveDataMasker(settings.secret_mask_patterns)
        selected_browser = browser or PlaywrightBrowserAdapter(
            artifact_store=artifact_store,
            navigation_timeout_ms=settings.page_navigation_timeout_seconds * 1000,
            max_dom_chars=settings.max_dom_chars,
            navigation_guard=network.navigation_guard,
            launch_args=_browser_launch_args(),
            logger=logger,
            configured_concurrency=settings.max_parallel_pages_per_run,
            max_browser_contexts=settings.max_browser_contexts_per_run,
            accessibility=AxeCoreScanner(
                timeout_seconds=settings.accessibility.scan_timeout_seconds,
                load_wait_seconds=settings.accessibility.load_wait_seconds,
                max_nodes_per_rule=settings.accessibility.max_nodes_per_rule,
            ),
        )
        link_cache = CachedLinkCheck(network.link_check)
        aggregation = FindingAggregationService()
        narrative = AssistiveNarrativeService()
        report_renderer = SimpleReportRenderer(
            affected_url_sample_size=settings.report_affected_url_sample_size,
            artifact_store=artifact_store,
        )
        retry_policy = RetryPolicy(
            max_retries=settings.max_retries_per_operation,
            base_delay_ms=settings.retry_base_delay_ms,
            max_delay_ms=settings.retry_max_delay_ms,
            jitter_ratio=settings.retry_jitter_ratio,
        )
        selected_lighthouse = lighthouse or LighthouseCliAdapter(
            target_policy=target_policy,
            artifact_store=artifact_store,
            settings=settings.performance,
            retry_policy=retry_policy,
        )
        coordinator = AgentExecutionCoordinator(
            agents=build_agent_handlers(
                target_policy=target_policy,
                header_probe=network.header_probe,
                masker=masker,
                settings=settings,
                lighthouse=selected_lighthouse,
                cost_governor=cost_governor,
                logger=logger,
                link_cache=link_cache,
            ),
            logger=logger,
            metrics=metrics,
            max_in_flight=settings.max_agent_tasks_in_flight_per_run,
        )
        validate_analysis_run = ValidateAnalysisRun(
            repository=repository,
            target_policy=target_policy,
            cost_governor=cost_governor,
            logger=logger,
            metrics=metrics,
        )
        browser_evidence_collector = BrowserEvidenceCollector(
            browser=selected_browser,
            artifact_store=artifact_store,
            cost_governor=cost_governor,
            masker=masker,
            logger=logger,
            retry_policy=retry_policy,
        )
        publish_run_report = PublishRunReport(
            repository=repository,
            artifact_store=artifact_store,
            report_renderer=report_renderer,
            logger=logger,
            report_retention_days=settings.report_retention_days,
            page_analysis_batch_size=settings.page_analysis_batch_size,
        )
        plan_analysis_run = PlanAnalysisRun(
            repository=repository,
            crawl_planner=crawl_planner,
            discovery_batch_processor=DiscoveryBatchProcessor(
                link_discovery=HtmlLinkDiscovery(fetch_html=network.html_fetcher.fetch),
                max_in_flight=settings.max_discovery_fetches_in_flight,
            ),
            candidate_sanitizer=candidate_sanitizer,
            logger=logger,
            max_discovered_urls=settings.max_discovered_urls,
            page_analysis_batch_size=settings.page_analysis_batch_size,
            planning_timeout_seconds=(
                settings.crawl_discovery.planning_timeout_seconds
            ),
            planning_policy=lambda deadline: build_target_policy(
                settings,
                PlanningDnsResolver(dns_resolver, deadline),
            ),
            site_discovery=build_site_discovery(
                settings.crawl_discovery,
                network.document_fetcher,
                retry_policy,
                crawl_planner.normalize_url,
                logger,
                written_url=crawl_planner.written_url,
            ),
            max_lighthouse_pages_per_run=settings.performance.max_lighthouse_pages_per_run,
        )
        process_inspection_batch = ProcessInspectionBatch(
            repository=repository,
            browser_evidence_collector=browser_evidence_collector,
            agent_execution_coordinator=coordinator,
            finding_aggregation=aggregation,
            logger=logger,
            metrics=metrics,
            run_timeout_seconds=settings.run_timeout_seconds,
            max_parallel_pages=settings.max_parallel_pages_per_run,
            capture_screenshots=settings.capture_screenshots,
            link_cache=link_cache,
        )
        process_analysis_run = ProcessAnalysisRun(
            repository=repository,
            validate_analysis_run=validate_analysis_run,
            plan_analysis_run=plan_analysis_run,
            process_inspection_batch=process_inspection_batch,
            aggregate_inspection_batches=AggregateInspectionBatches(
                artifact_store=artifact_store,
                finding_aggregation=aggregation,
                narrative=narrative,
            ),
            publish_run_report=publish_run_report,
            artifact_store=artifact_store,
            report_renderer=report_renderer,
            logger=logger,
            metrics=metrics,
            run_timeout_seconds=settings.run_timeout_seconds,
            website_run_timeout_seconds=settings.website_run_timeout_seconds,
            page_analysis_batch_size=settings.page_analysis_batch_size,
        )
        run_scan_worker = RunScanWorker(
            repository=repository,
            process_analysis_run=process_analysis_run,
            logger=logger,
            lease_seconds=settings.lease_seconds,
        )
        job_launcher = (
            InlineJobLauncher(process_analysis_run)
            if settings.runtime_environment in LOCAL_ENVIRONMENTS
            else ThreadedJobLauncher(run_scan_worker)
        )
        dispatch_queued_runs = DispatchQueuedRuns(
            repository=repository,
            job_launcher=job_launcher,
            logger=logger,
            metrics=metrics,
            max_active_runs_global=settings.max_active_runs_global,
            lease_seconds=settings.lease_seconds,
            max_lease_attempts=settings.max_lease_attempts,
            application_version=settings.application_version,
        )
        return cls(
            settings=settings,
            repository=repository,
            start_analysis_run=StartAnalysisRun(
                repository=repository,
                logger=logger,
                max_queued_runs_global=settings.max_queued_runs_global,
            ),
            validate_analysis_run=validate_analysis_run,
            plan_analysis_run=plan_analysis_run,
            get_run_status=GetRunStatus(repository=repository, logger=logger),
            publish_run_report=publish_run_report,
            browser_evidence_collector=browser_evidence_collector,
            agent_execution_coordinator=coordinator,
            process_analysis_run=process_analysis_run,
            dispatch_queued_runs=dispatch_queued_runs,
            run_scan_worker=run_scan_worker,
            expire_retained_data=ExpireRetainedData(
                repository=repository,
                artifact_store=artifact_store,
                logger=logger,
                metrics=metrics,
                artifact_retention_days=settings.artifact_retention_days,
                report_retention_days=settings.report_retention_days,
                metadata_retention_days=settings.metadata_retention_days,
            ),
            metrics=metrics,
            logger=logger,
            artifact_store=artifact_store,
        )

    @staticmethod
    def _build_persistence(
        settings: Settings,
        logger: StructuredLoggerPort,
    ) -> Tuple[ScanRepositoryPort, ArtifactStorePort]:
        """Select filesystem or external persistence adapters from environment."""
        if settings.runtime_environment in LOCAL_ENVIRONMENTS:
            return (
                SqliteScanRepository(settings.database_path, logger=logger),
                FilesystemArtifactStore(settings.artifact_root),
            )
        if settings.runtime_environment not in EXTERNAL_PERSISTENCE_ENVIRONMENTS:
            raise ValidationError("unsupported runtime environment for persistence")
        if not settings.database_url or not settings.s3_bucket:
            raise ValidationError("external persistence configuration is incomplete")
        return (
            PostgresScanRepository(settings.database_url, logger=logger),
            S3ArtifactStore(
                bucket=settings.s3_bucket,
                endpoint_url=settings.s3_endpoint_url,
                access_key_id=settings.s3_access_key_id,
                secret_access_key=settings.s3_secret_access_key,
                region_name=settings.s3_region,
            ),
        )


def _browser_launch_args() -> Tuple[str, ...]:
    """Chromium flags from BROWSER_LAUNCH_ARGS (comma-separated)."""
    raw = os.environ.get("BROWSER_LAUNCH_ARGS", "--disable-dev-shm-usage")
    return tuple(part.strip() for part in raw.split(",") if part.strip())
