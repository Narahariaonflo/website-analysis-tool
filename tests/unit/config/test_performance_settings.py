"""Unit tests for performance/Lighthouse settings."""

import pytest

from config.performance_settings import PerformanceSettings
from domain.exceptions.errors import ValidationError


def test_performance_settings_validate_timeouts() -> None:
    """Invalid Lighthouse caps fail closed at startup."""
    settings = PerformanceSettings(
        lighthouse_timeout_seconds=0,
        max_lighthouse_pages_per_run=1,
        max_lighthouse_tasks_in_flight=1,
        lighthouse_cli_command="npx",
    )
    with pytest.raises(ValidationError):
        settings.validate()