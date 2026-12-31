"""Settings for sampled Lighthouse performance measurement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from config.loading import read_int
from domain.exceptions.errors import ValidationError


@dataclass(frozen=True)
class PerformanceSettings:
    """Time budget, sampling cap, and CLI options for Lighthouse."""

    lighthouse_timeout_seconds: int
    max_lighthouse_pages_per_run: int
    max_lighthouse_tasks_in_flight: int
    lighthouse_cli_command: str

    @classmethod
    def load(cls, env: Mapping[str, str], config: Mapping[str, Any]) -> "PerformanceSettings":
        """Load from JSON config with environment overrides, then validate."""

        def _int(name: str, fallback: int) -> int:
            return read_int(env, name.upper(), config.get(name, fallback))

        settings = cls(
            lighthouse_timeout_seconds=_int("lighthouse_timeout_seconds", 120),
            max_lighthouse_pages_per_run=_int("max_lighthouse_calls_per_run", 10),
            max_lighthouse_tasks_in_flight=_int("max_lighthouse_tasks_per_run", 1),
            lighthouse_cli_command=env.get(
                "LIGHTHOUSE_CLI_COMMAND",
                str(config.get("lighthouse_cli_command", "npx")),
            ).strip(),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Fail startup on unusable Lighthouse limits."""
        if self.lighthouse_timeout_seconds < 1:
            raise ValidationError("LIGHTHOUSE_TIMEOUT_SECONDS must be >= 1")
        if self.max_lighthouse_pages_per_run < 1:
            raise ValidationError("MAX_LIGHTHOUSE_CALLS_PER_RUN must be >= 1")
        if self.max_lighthouse_tasks_in_flight < 1:
            raise ValidationError("MAX_LIGHTHOUSE_TASKS_PER_RUN must be >= 1")
        if not self.lighthouse_cli_command:
            raise ValidationError("LIGHTHOUSE_CLI_COMMAND must not be empty")