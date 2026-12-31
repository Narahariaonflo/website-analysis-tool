"""Unit tests for Lighthouse JSON normalization."""

import json
from pathlib import Path

from adapters.outbound.analysis.lighthouse_metrics import extract_reported_metrics
from adapters.outbound.analysis.threshold_lighthouse import MappingLighthouseAdapter


_FIXTURE_JSON = Path(__file__).resolve().parents[2] / "fixtures" / "lighthouse" / "performance-minimal.json"


def test_extract_reported_metrics_includes_only_numeric_audits() -> None:
    """LCP and CLS are kept; missing INP is not invented."""
    report = json.loads(_FIXTURE_JSON.read_text(encoding="utf-8"))
    metrics = extract_reported_metrics(report)
    assert metrics["largest_contentful_paint"] == 601.5
    assert metrics["cumulative_layout_shift"] == 0.0
    assert "interaction_to_next_paint" not in metrics


def test_mapping_adapter_is_not_a_real_lighthouse_measurement() -> None:
    """Fixture mapping returns no metrics for URLs outside its static map."""
    adapter = MappingLighthouseAdapter(
        {"/performance/": {"largest_contentful_paint": 4000.0}},
    )
    live = adapter.run_audit("https://customer.example.com/catalog")
    assert live.metrics == {}
    assert live.artifact_ref is not None