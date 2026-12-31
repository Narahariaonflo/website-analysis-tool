"""Startup configuration invariant checks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from config.environment import LOCAL_ENVIRONMENTS, validate_runtime_environment
from domain.exceptions.errors import ValidationError

if TYPE_CHECKING:
    from config.settings import Settings

_MAX_REDIRECTS_CEILING = 10


def validate_settings(settings: "Settings") -> None:
    """Validate configuration invariants before dependency construction."""
    if not settings.app_name.strip():
        raise ValidationError("APP_NAME must not be empty")
    validate_runtime_environment(
        settings.runtime_environment,
        settings.database_url,
        settings.s3_bucket,
        settings.s3_endpoint_url,
        settings.s3_access_key_id,
        settings.s3_secret_access_key,
    )
    if not settings.s3_region.strip():
        raise ValidationError("S3_REGION must not be empty")
    if not settings.development_tenant_id.strip():
        raise ValidationError("DEVELOPMENT_TENANT_ID must not be empty")
    if not settings.guardrail_policy_version.strip():
        raise ValidationError("GUARDRAIL_POLICY_VERSION must not be empty")
    if not settings.application_version.strip():
        raise ValidationError("APPLICATION_VERSION must not be empty")
    if settings.max_pages < 1:
        raise ValidationError("MAX_PAGES must be >= 1")
    if settings.page_analysis_batch_size < 1:
        raise ValidationError("PAGE_ANALYSIS_BATCH_SIZE must be >= 1")
    if settings.max_pages_ceiling < 1:
        raise ValidationError("MAX_PAGES_CEILING must be >= 1")
    if settings.max_pages > settings.max_pages_ceiling:
        raise ValidationError("MAX_PAGES must be <= MAX_PAGES_CEILING")
    if settings.page_analysis_batch_size > settings.max_pages_ceiling:
        raise ValidationError("PAGE_ANALYSIS_BATCH_SIZE must be <= MAX_PAGES_CEILING")
    if settings.max_browser_contexts_per_run < 1:
        raise ValidationError("MAX_BROWSER_CONTEXTS_PER_RUN must be >= 1")
    if settings.max_parallel_pages_per_run < 1:
        raise ValidationError("MAX_PARALLEL_PAGES_PER_RUN must be >= 1")
    if settings.max_parallel_pages_per_run > settings.max_browser_contexts_per_run:
        raise ValidationError(
            "MAX_PARALLEL_PAGES_PER_RUN must be <= MAX_BROWSER_CONTEXTS_PER_RUN",
        )
    pages_budget = settings.resource_limits.get("pages")
    if pages_budget is not None and pages_budget < settings.max_pages_ceiling:
        raise ValidationError("resource_limits.pages must be >= MAX_PAGES_CEILING")
    screenshot_budget = settings.resource_limits.get("screenshots")
    if (
        settings.capture_screenshots
        and screenshot_budget is not None
        and screenshot_budget < settings.max_pages_ceiling
    ):
        raise ValidationError(
            "resource_limits.screenshots must be >= MAX_PAGES_CEILING",
        )
    if settings.max_depth < 0:
        raise ValidationError("MAX_DEPTH must be >= 0")
    if settings.max_depth_ceiling < settings.max_depth:
        raise ValidationError("MAX_DEPTH_CEILING must be >= MAX_DEPTH")
    if settings.run_timeout_seconds < 1:
        raise ValidationError("RUN_TIMEOUT_SECONDS must be >= 1")
    if settings.website_run_timeout_seconds < settings.run_timeout_seconds:
        raise ValidationError(
            "WEBSITE_RUN_TIMEOUT_SECONDS must be >= RUN_TIMEOUT_SECONDS",
        )
    if settings.max_retries_per_operation < 0:
        raise ValidationError("MAX_RETRIES_PER_OPERATION must be >= 0")
    if settings.retry_base_delay_ms < 1:
        raise ValidationError("RETRY_BASE_DELAY_MS must be >= 1")
    if settings.retry_max_delay_ms < settings.retry_base_delay_ms:
        raise ValidationError("RETRY_MAX_DELAY_MS must be >= RETRY_BASE_DELAY_MS")
    if not 0.0 <= settings.retry_jitter_ratio <= 1.0:
        raise ValidationError("RETRY_JITTER_RATIO must be between 0.0 and 1.0")
    if settings.max_url_length_bytes < 1:
        raise ValidationError("MAX_URL_LENGTH_BYTES must be >= 1")
    if settings.max_discovered_urls < 1:
        raise ValidationError("MAX_DISCOVERED_URLS must be >= 1")
    if settings.max_agent_tasks_in_flight_per_run < 1:
        raise ValidationError("MAX_AGENT_TASKS_IN_FLIGHT_PER_RUN must be >= 1")
    if settings.max_discovery_fetches_in_flight < 1:
        raise ValidationError("MAX_DISCOVERY_FETCHES_IN_FLIGHT must be >= 1")
    if settings.page_navigation_timeout_seconds < 1:
        raise ValidationError("PAGE_NAVIGATION_TIMEOUT_SECONDS must be >= 1")
    if settings.http_probe_timeout_seconds < 1:
        raise ValidationError("HTTP_PROBE_TIMEOUT_SECONDS must be >= 1")
    if not 0 <= settings.max_redirects_per_navigation <= _MAX_REDIRECTS_CEILING:
        raise ValidationError(
            f"MAX_REDIRECTS_PER_NAVIGATION must be between 0 and {_MAX_REDIRECTS_CEILING}",
        )
    if settings.max_dom_chars < 1:
        raise ValidationError("MAX_DOM_CHARS must be >= 1")
    if settings.max_html_fetch_bytes < 1:
        raise ValidationError("MAX_HTML_FETCH_BYTES must be >= 1")
    if settings.lease_seconds < 1:
        raise ValidationError("LEASE_SECONDS must be >= 1")
    if settings.max_lease_attempts < 1:
        raise ValidationError("MAX_LEASE_ATTEMPTS must be >= 1")
    if settings.max_active_runs_global < 1:
        raise ValidationError("MAX_ACTIVE_RUNS_GLOBAL must be >= 1")
    if settings.max_queued_runs_global < 1:
        raise ValidationError("MAX_QUEUED_RUNS_GLOBAL must be >= 1")
    if settings.artifact_retention_days < 1:
        raise ValidationError("ARTIFACT_RETENTION_DAYS must be >= 1")
    if settings.report_retention_days < 1:
        raise ValidationError("REPORT_RETENTION_DAYS must be >= 1")
    if settings.metadata_retention_days < 1:
        raise ValidationError("METADATA_RETENTION_DAYS must be >= 1")
    if settings.report_affected_url_sample_size < 1:
        raise ValidationError("REPORT_AFFECTED_URL_SAMPLE_SIZE must be >= 1")
    if not settings.allowed_target_ports or any(
        port < 1 or port > 65535 for port in settings.allowed_target_ports
    ):
        raise ValidationError("allowed_target_ports must contain valid ports")
    if any(not prefix.startswith("/") for prefix in settings.denied_path_prefixes):
        raise ValidationError("denied_path_prefixes must start with '/'")
    if not settings.non_document_url_extensions:
        raise ValidationError("non_document_url_extensions must not be empty")
    if any(not item or "." in item or "/" in item for item in settings.non_document_url_extensions):
        raise ValidationError("non_document_url_extensions must be extension tokens")
    if any(not name.strip() for name in settings.non_document_query_parameters):
        raise ValidationError("non_document_query_parameters must not contain empty names")
    if not settings.secret_mask_patterns:
        raise ValidationError("secret_mask_patterns must not be empty")
    if not settings.performance_thresholds:
        raise ValidationError("performance_thresholds must not be empty")
    if not settings.latency_thresholds_ms:
        raise ValidationError("latency_thresholds_ms must not be empty")
    if not settings.resource_limits or any(
        value < 0 for value in settings.resource_limits.values()
    ):
        raise ValidationError("resource_limits must be non-empty and non-negative")
    valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    if settings.log_level not in valid_levels:
        raise ValidationError(f"LOG_LEVEL must be one of {sorted(valid_levels)}")
    if settings.allow_loopback_targets and settings.runtime_environment not in LOCAL_ENVIRONMENTS:
        raise ValidationError(
            "ALLOW_LOOPBACK_TARGETS is permitted only in local/test",
        )
