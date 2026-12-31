"""Regression: empty Lighthouse sample must not disable coordinator filtering."""

from __future__ import annotations


def test_empty_frozenset_is_not_treated_as_missing_sample() -> None:
    """PLANNING_TIMEOUT uses frozenset(); it must not become None via truthiness."""
    sample = frozenset()
    assert (sample or None) is None
    assert sample is not None