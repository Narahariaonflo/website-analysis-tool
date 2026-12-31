"""Tests for validated configuration loading."""

import json
from pathlib import Path

import pytest

from config.settings import Settings
from domain.exceptions.errors import ValidationError


def write_config(path: Path) -> None:
    """Write a complete test configuration."""
    path.write_text(
        json.dumps(
            {
                "app_name": "ORCA Test",
                "runtime_environment": "test",
                "development_tenant_id": "test-tenant",
                "guardrail_policy_version": "test-v1",
                "data_dir": ".test-data",
                "database_filename": "test.sqlite3",
                "artifact_directory": "artifacts",
                "max_pages": 10,
                "page_analysis_batch_size": 20,
                "max_pages_ceiling": 100,
                "max_parallel_pages_per_run": 2,
                "max_browser_contexts_per_run": 2,
                "max_depth": 2,
                "max_depth_ceiling": 4,
                "run_timeout_seconds": 900,
                "website_run_timeout_seconds": 3600,
                "capture_screenshots": True,
                "max_retries_per_operation": 2,
                "retry_base_delay_ms": 500,
                "retry_max_delay_ms": 5000,
                "retry_jitter_ratio": 0.2,
                "max_url_length_bytes": 2048,
                "max_discovered_urls": 200,
                "max_agent_tasks_in_flight_per_run": 8,
                "max_discovery_fetches_in_flight": 8,
                "page_navigation_timeout_seconds": 30,
                "http_probe_timeout_seconds": 10,
                "max_dom_chars": 200000,
                "max_html_fetch_bytes": 500000,
                "allowed_target_ports": [80, 443],
                "denied_target_domains": [],
                "denied_path_prefixes": ["/admin", "/logout"],
                "tracking_query_parameters": ["utm_source"],
                "non_document_url_extensions": ["css", "js", "woff2"],
                "non_document_query_parameters": ["ical"],
                "secret_mask_patterns": ["(?i)(api[_-]?key\\s*[=:]\\s*)(\\S+)"],
                "report_affected_url_sample_size": 5,
                "psi_enabled": False,
                "performance_thresholds": {"largest_contentful_paint": 2500},
                "latency_thresholds_ms": {"ttfb": 800},
                "resource_limits": {"pages": 100, "browser_minutes": 20, "screenshots": 100},
                "log_level": "INFO",
            },
        ),
        encoding="utf-8",
    )


def test_environment_overrides_config_file(tmp_path: Path) -> None:
    """Environment values override the committed defaults."""
    path = tmp_path / "defaults.json"
    write_config(path)

    settings = Settings.load(
        environ={"MAX_PAGES": "3", "LOG_LEVEL": "debug"},
        config_path=path,
    )

    assert settings.max_pages == 3
    assert settings.max_depth == 2
    assert settings.log_level == "DEBUG"


def test_invalid_integer_has_clear_error(tmp_path: Path) -> None:
    """Invalid numeric environment values fail during startup."""
    path = tmp_path / "defaults.json"
    write_config(path)

    with pytest.raises(ValidationError, match="MAX_PAGES must be an integer"):
        Settings.load(environ={"MAX_PAGES": "many"}, config_path=path)


def test_default_guardrails_are_loaded(tmp_path: Path) -> None:
    """Committed defaults produce a complete immutable guardrail profile."""
    path = tmp_path / "defaults.json"
    write_config(path)

    settings = Settings.load(environ={}, config_path=path)

    assert settings.max_pages == 10
    assert settings.page_analysis_batch_size == 20
    assert settings.max_pages_ceiling == 100
    assert settings.max_parallel_pages_per_run == 2
    assert settings.max_depth_ceiling == 4
    assert settings.run_timeout_seconds == 900
    assert settings.max_retries_per_operation == 2
    assert settings.retry_jitter_ratio == 0.2


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"MAX_PAGES": "0"}, "MAX_PAGES must be >= 1"),
        ({"PAGE_ANALYSIS_BATCH_SIZE": "0"}, "PAGE_ANALYSIS_BATCH_SIZE must be >= 1"),
        ({"MAX_PAGES": "101"}, "MAX_PAGES must be <= MAX_PAGES_CEILING"),
        ({"MAX_DISCOVERY_FETCHES_IN_FLIGHT": "0"}, "MAX_DISCOVERY_FETCHES_IN_FLIGHT must be >= 1"),
        ({"MAX_DEPTH": "-1"}, "MAX_DEPTH must be >= 0"),
        ({"MAX_DEPTH_CEILING": "1"}, "MAX_DEPTH_CEILING must be >= MAX_DEPTH"),
        ({"RUN_TIMEOUT_SECONDS": "0"}, "RUN_TIMEOUT_SECONDS must be >= 1"),
        ({"MAX_RETRIES_PER_OPERATION": "-1"}, "MAX_RETRIES_PER_OPERATION must be >= 0"),
        ({"RETRY_JITTER_RATIO": "1.1"}, "RETRY_JITTER_RATIO must be between"),
        ({"LOG_LEVEL": "verbose"}, "LOG_LEVEL must be one of"),
        ({"LEASE_SECONDS": "0"}, "LEASE_SECONDS must be >= 1"),
        ({"MAX_LEASE_ATTEMPTS": "0"}, "MAX_LEASE_ATTEMPTS must be >= 1"),
        ({"APPLICATION_VERSION": " "}, "APPLICATION_VERSION must not be empty"),
        (
            {
                "RUNTIME_ENVIRONMENT": "production",
                "ALLOW_LOOPBACK_TARGETS": "true",
                "DATABASE_URL": "postgres://example",
                "S3_BUCKET": "artifacts",
            },
            "ALLOW_LOOPBACK_TARGETS is permitted only in local/test",
        ),
    ],
)
def test_invalid_guardrail_relationships_fail_startup(
    tmp_path: Path,
    override: dict[str, str],
    message: str,
) -> None:
    """Unsafe or inconsistent startup values are rejected."""
    path = tmp_path / "defaults.json"
    write_config(path)

    with pytest.raises(ValidationError, match=message):
        Settings.load(environ=override, config_path=path)


def test_redirect_limit_defaults_to_guardrail_and_accepts_override(
    tmp_path: Path,
) -> None:
    """MAX_REDIRECTS_PER_NAVIGATION is configurable."""
    path = tmp_path / "defaults.json"
    write_config(path)

    assert Settings.load(environ={}, config_path=path).max_redirects_per_navigation == 5
    overridden = Settings.load(
        environ={"MAX_REDIRECTS_PER_NAVIGATION": "0"},
        config_path=path,
    )
    assert overridden.max_redirects_per_navigation == 0


@pytest.mark.parametrize("value", ["-1", "11"])
def test_redirect_limit_outside_ceiling_fails_startup(
    tmp_path: Path,
    value: str,
) -> None:
    """The documented hard ceiling is enforced."""
    path = tmp_path / "defaults.json"
    write_config(path)

    with pytest.raises(ValidationError, match="MAX_REDIRECTS_PER_NAVIGATION"):
        Settings.load(
            environ={"MAX_REDIRECTS_PER_NAVIGATION": value},
            config_path=path,
        )



def test_crawl_discovery_defaults_and_overrides() -> None:
    """Crawler identity and limits come from config with env overrides."""
    defaults = Settings.load(environ={}).crawl_discovery
    assert defaults.user_agent == "orca-link-discovery/1.0"
    assert defaults.sitemap_max_urls == 200
    overridden = Settings.load(
        environ={"CRAWLER_USER_AGENT": "audit-bot/3", "SITEMAP_MAX_URLS": "7"},
    ).crawl_discovery
    assert (overridden.user_agent, overridden.sitemap_max_urls) == ("audit-bot/3", 7)


@pytest.mark.parametrize(
    "environ",
    [
        {"CRAWLER_USER_AGENT": ""},
        {"CRAWLER_USER_AGENT": "bad agent\r\nX-Injected: 1"},
        {"ROBOTS_MAX_BYTES": "0"},
        {"SITEMAP_MAX_BYTES": "0"},
        {"SITEMAP_MAX_DOCUMENTS": "-1"},
        {"SITEMAP_TIMEOUT_SECONDS": "0"},
    ],
)
def test_invalid_crawl_discovery_settings_fail_startup(environ) -> None:
    """Header injection and unusable limits are rejected."""
    with pytest.raises(ValidationError):
        Settings.load(environ=environ)
