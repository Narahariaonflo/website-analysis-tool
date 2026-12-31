"""Validated application configuration."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import FrozenSet, Mapping, Optional, Tuple

from config.accessibility_settings import AccessibilitySettings
from config.performance_settings import PerformanceSettings
from config.discovery_settings import CrawlDiscoverySettings
from config.loading import read_bool, read_config, read_float, read_int


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "defaults.json"


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings loaded from config and environment."""

    app_name: str
    runtime_environment: str
    development_tenant_id: str
    guardrail_policy_version: str
    database_path: Path
    artifact_root: Path
    database_url: Optional[str]
    s3_bucket: Optional[str]
    s3_endpoint_url: Optional[str]
    s3_access_key_id: Optional[str]
    s3_secret_access_key: Optional[str]
    s3_region: str
    max_pages: int
    page_analysis_batch_size: int
    max_pages_ceiling: int
    max_parallel_pages_per_run: int
    max_browser_contexts_per_run: int
    max_depth: int
    max_depth_ceiling: int
    run_timeout_seconds: int
    website_run_timeout_seconds: int
    capture_screenshots: bool
    max_retries_per_operation: int
    retry_base_delay_ms: int
    retry_max_delay_ms: int
    retry_jitter_ratio: float
    max_url_length_bytes: int
    max_discovered_urls: int
    max_agent_tasks_in_flight_per_run: int
    max_discovery_fetches_in_flight: int
    page_navigation_timeout_seconds: int
    http_probe_timeout_seconds: int
    max_redirects_per_navigation: int
    max_dom_chars: int
    max_html_fetch_bytes: int
    allowed_target_ports: FrozenSet[int]
    denied_target_domains: FrozenSet[str]
    denied_path_prefixes: FrozenSet[str]
    tracking_query_parameters: FrozenSet[str]
    non_document_url_extensions: FrozenSet[str]
    non_document_query_parameters: FrozenSet[str]
    secret_mask_patterns: Tuple[str, ...]
    psi_enabled: bool
    performance_thresholds: Mapping[str, float]
    latency_thresholds_ms: Mapping[str, float]
    resource_limits: Mapping[str, float]
    log_level: str
    allow_loopback_targets: bool
    application_version: str
    lease_seconds: int
    max_lease_attempts: int
    max_active_runs_global: int
    max_queued_runs_global: int
    artifact_retention_days: int
    report_retention_days: int
    metadata_retention_days: int
    report_affected_url_sample_size: int
    crawl_discovery: CrawlDiscoverySettings
    accessibility: AccessibilitySettings
    performance: PerformanceSettings

    @classmethod
    def load(
        cls,
        environ: Optional[Mapping[str, str]] = None,
        config_path: Optional[Path] = None,
    ) -> "Settings":
        """Load validated settings from a JSON config with environment overrides."""
        env = environ if environ is not None else os.environ
        path = config_path or Path(env.get("APP_CONFIG_FILE", _DEFAULT_CONFIG_PATH))
        config = read_config(path)
        data_root = Path(env.get("APP_DATA_DIR", str(config["data_dir"])))
        settings = cls(
            app_name=env.get("APP_NAME", str(config["app_name"])),
            runtime_environment=env.get(
                "RUNTIME_ENVIRONMENT",
                str(config["runtime_environment"]),
            ).lower(),
            development_tenant_id=env.get(
                "DEVELOPMENT_TENANT_ID",
                str(config["development_tenant_id"]),
            ),
            guardrail_policy_version=env.get(
                "GUARDRAIL_POLICY_VERSION",
                str(config["guardrail_policy_version"]),
            ),
            database_path=data_root / str(config["database_filename"]),
            artifact_root=data_root / str(config["artifact_directory"]),
            database_url=env.get("DATABASE_URL"),
            s3_bucket=env.get("S3_BUCKET"),
            s3_endpoint_url=env.get("S3_ENDPOINT_URL"),
            s3_access_key_id=env.get("S3_ACCESS_KEY_ID"),
            s3_secret_access_key=env.get("S3_SECRET_ACCESS_KEY"),
            s3_region=env.get("S3_REGION", "us-east-1"),
            max_pages=read_int(env, "MAX_PAGES", config["max_pages"]),
            page_analysis_batch_size=read_int(
                env,
                "PAGE_ANALYSIS_BATCH_SIZE",
                config.get("page_analysis_batch_size", 20),
            ),
            max_pages_ceiling=read_int(
                env,
                "MAX_PAGES_CEILING",
                config.get("max_pages_ceiling", config.get("page_analysis_batch_size", 20)),
            ),
            max_parallel_pages_per_run=read_int(
                env,
                "MAX_PARALLEL_PAGES_PER_RUN",
                config.get("max_parallel_pages_per_run", 2),
            ),
            max_browser_contexts_per_run=read_int(
                env,
                "MAX_BROWSER_CONTEXTS_PER_RUN",
                config.get("max_browser_contexts_per_run", 2),
            ),
            max_depth=read_int(env, "MAX_DEPTH", config["max_depth"]),
            max_depth_ceiling=read_int(
                env,
                "MAX_DEPTH_CEILING",
                config["max_depth_ceiling"],
            ),
            run_timeout_seconds=read_int(
                env,
                "RUN_TIMEOUT_SECONDS",
                config["run_timeout_seconds"],
            ),
            website_run_timeout_seconds=read_int(
                env,
                "WEBSITE_RUN_TIMEOUT_SECONDS",
                config.get("website_run_timeout_seconds", 3600),
            ),
            capture_screenshots=read_bool(
                env,
                "CAPTURE_SCREENSHOTS",
                config.get("capture_screenshots", True),
            ),
            max_retries_per_operation=read_int(
                env,
                "MAX_RETRIES_PER_OPERATION",
                config["max_retries_per_operation"],
            ),
            retry_base_delay_ms=read_int(
                env,
                "RETRY_BASE_DELAY_MS",
                config["retry_base_delay_ms"],
            ),
            retry_max_delay_ms=read_int(
                env,
                "RETRY_MAX_DELAY_MS",
                config["retry_max_delay_ms"],
            ),
            retry_jitter_ratio=read_float(
                env,
                "RETRY_JITTER_RATIO",
                config["retry_jitter_ratio"],
            ),
            max_url_length_bytes=read_int(
                env,
                "MAX_URL_LENGTH_BYTES",
                config["max_url_length_bytes"],
            ),
            max_discovered_urls=read_int(
                env,
                "MAX_DISCOVERED_URLS",
                config["max_discovered_urls"],
            ),
            max_agent_tasks_in_flight_per_run=read_int(
                env,
                "MAX_AGENT_TASKS_IN_FLIGHT_PER_RUN",
                config["max_agent_tasks_in_flight_per_run"],
            ),
            max_discovery_fetches_in_flight=read_int(
                env,
                "MAX_DISCOVERY_FETCHES_IN_FLIGHT",
                config["max_discovery_fetches_in_flight"],
            ),
            page_navigation_timeout_seconds=read_int(
                env,
                "PAGE_NAVIGATION_TIMEOUT_SECONDS",
                config["page_navigation_timeout_seconds"],
            ),
            http_probe_timeout_seconds=read_int(
                env,
                "HTTP_PROBE_TIMEOUT_SECONDS",
                config["http_probe_timeout_seconds"],
            ),
            max_redirects_per_navigation=read_int(
                env,
                "MAX_REDIRECTS_PER_NAVIGATION",
                config.get("max_redirects_per_navigation", 5),
            ),
            max_dom_chars=read_int(
                env,
                "MAX_DOM_CHARS",
                config["max_dom_chars"],
            ),
            max_html_fetch_bytes=read_int(
                env,
                "MAX_HTML_FETCH_BYTES",
                config["max_html_fetch_bytes"],
            ),
            allowed_target_ports=frozenset(
                int(port) for port in config["allowed_target_ports"]
            ),
            denied_target_domains=frozenset(
                str(domain).lower() for domain in config["denied_target_domains"]
            ),
            denied_path_prefixes=frozenset(
                str(prefix).lower() for prefix in config["denied_path_prefixes"]
            ),
            tracking_query_parameters=frozenset(
                str(name).lower() for name in config["tracking_query_parameters"]
            ),
            non_document_url_extensions=frozenset(
                str(item).lower().lstrip(".")
                for item in config["non_document_url_extensions"]
            ),
            non_document_query_parameters=frozenset(
                str(name).lower()
                for name in config["non_document_query_parameters"]
            ),
            secret_mask_patterns=tuple(
                str(pattern) for pattern in config["secret_mask_patterns"]
            ),
            psi_enabled=str(
                env.get("PSI_ENABLED", config["psi_enabled"]),
            ).lower()
            in {"1", "true", "yes"},
            performance_thresholds={
                str(name): float(value)
                for name, value in config["performance_thresholds"].items()
            },
            latency_thresholds_ms={
                str(name): float(value)
                for name, value in config["latency_thresholds_ms"].items()
            },
            resource_limits={
                str(name): float(value)
                for name, value in config["resource_limits"].items()
            },
            log_level=env.get("LOG_LEVEL", str(config["log_level"])).upper(),
            allow_loopback_targets=read_bool(
                env,
                "ALLOW_LOOPBACK_TARGETS",
                False,
            ),
            application_version=env.get(
                "APPLICATION_VERSION",
                str(config.get("application_version", "0.1.0")),
            ),
            lease_seconds=read_int(
                env,
                "LEASE_SECONDS",
                config.get("lease_seconds", 300),
            ),
            max_lease_attempts=read_int(
                env,
                "MAX_LEASE_ATTEMPTS",
                config.get("max_lease_attempts", 3),
            ),
            max_active_runs_global=read_int(
                env,
                "MAX_ACTIVE_RUNS_GLOBAL",
                config.get("max_active_runs_global", 10),
            ),
            max_queued_runs_global=read_int(
                env,
                "MAX_QUEUED_RUNS_GLOBAL",
                config.get("max_queued_runs_global", 100),
            ),
            artifact_retention_days=read_int(
                env,
                "ARTIFACT_RETENTION_DAYS",
                config.get("artifact_retention_days", 7),
            ),
            report_retention_days=read_int(
                env,
                "REPORT_RETENTION_DAYS",
                config.get("report_retention_days", 30),
            ),
            metadata_retention_days=read_int(
                env,
                "METADATA_RETENTION_DAYS",
                config.get("metadata_retention_days", 90),
            ),
            report_affected_url_sample_size=read_int(
                env,
                "REPORT_AFFECTED_URL_SAMPLE_SIZE",
                config.get("report_affected_url_sample_size", 5),
            ),
            crawl_discovery=CrawlDiscoverySettings.load(env, config),
            accessibility=AccessibilitySettings.load(env, config),
            performance=PerformanceSettings.load(env, config),
        )
        settings.validate()
        return settings

    @classmethod
    def from_env(cls) -> "Settings":
        """Load settings using the process environment."""
        return cls.load()

    def validate(self) -> None:
        """Validate configuration invariants before dependency construction."""
        from config.validation import validate_settings

        validate_settings(self)
