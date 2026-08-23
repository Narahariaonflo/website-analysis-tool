"""Unit tests for bounded S17 metrics."""

from pytest import raises

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from domain.exceptions.errors import ValidationError


def test_metrics_keep_bounded_dimensions_and_drop_forbidden_fields() -> None:
    """S17 samples accept only approved names and dimension keys."""
    metrics = InMemoryMetricsAdapter("test")

    metrics.increment(
        "analysis_run.outcome",
        dimensions={
            "tenant_id": "tenant-a",
            "scan_run_id": "run-1",
            "outcome": "PARTIAL",
            "secret": "do-not-keep",
            "page_html": "<html></html>",
        },
    )

    sample = metrics.samples[0]
    keys = dict(sample.dimensions)
    assert sample.name == "analysis_run.outcome"
    assert keys["environment"] == "test"
    assert keys["scan_run_id"] == "run-1"
    assert "secret" not in keys
    assert "page_html" not in keys


def test_prometheus_renderer_emits_sanitized_samples() -> None:
    """Operational samples render as Prometheus text."""
    metrics = InMemoryMetricsAdapter("test")
    metrics.increment("dispatch.claimed", dimensions={"outcome": "claimed"})
    body = metrics.render_prometheus()
    assert "dispatch_claimed" in body
    assert 'environment="test"' in body



def test_unsupported_metric_name_is_rejected() -> None:
    """Unknown metric names must not be recorded."""
    metrics = InMemoryMetricsAdapter("test")

    with raises(ValidationError, match="unsupported metric name"):
        metrics.increment("tokens.raw")
