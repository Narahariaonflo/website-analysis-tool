"""Validation for accessibility scan configuration."""

from __future__ import annotations

import pytest

from config.accessibility_settings import AccessibilitySettings
from domain.exceptions.errors import ValidationError


def test_defaults_validate() -> None:
    """Default-like values pass validation."""
    AccessibilitySettings(20, 5, 10, "minor").validate()


def test_load_wait_must_be_below_timeout() -> None:
    """Load wait cannot consume the full scan budget."""
    with pytest.raises(ValidationError):
        AccessibilitySettings(5, 5, 10, "minor").validate()


def test_minimum_impact_must_be_known() -> None:
    """Unknown impact floors are rejected at startup."""
    with pytest.raises(ValidationError):
        AccessibilitySettings(20, 5, 10, "unknown").validate()