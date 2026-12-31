"""Settings for the automated accessibility scan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from config.loading import read_int
from domain.exceptions.errors import ValidationError


_IMPACTS = ("minor", "moderate", "serious", "critical")


@dataclass(frozen=True)
class AccessibilitySettings:
    """Time budget, evidence bound, and reporting floor for axe-core."""

    scan_timeout_seconds: int
    load_wait_seconds: int
    max_nodes_per_rule: int
    minimum_impact: str

    @classmethod
    def load(
        cls,
        env: Mapping[str, str],
        config: Mapping[str, Any],
    ) -> "AccessibilitySettings":
        """Load from JSON config with environment overrides, then validate."""

        def _int(name: str, fallback: int) -> int:
            return read_int(env, name.upper(), config.get(name, fallback))

        settings = cls(
            scan_timeout_seconds=_int("accessibility_scan_timeout_seconds", 20),
            load_wait_seconds=_int("accessibility_load_wait_seconds", 5),
            max_nodes_per_rule=_int("accessibility_max_nodes_per_rule", 10),
            minimum_impact=env.get(
                "ACCESSIBILITY_MINIMUM_IMPACT",
                str(config.get("accessibility_minimum_impact", "minor")),
            ).lower(),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Fail startup on an unusable limit or impact name."""
        if self.scan_timeout_seconds < 1:
            raise ValidationError("ACCESSIBILITY_SCAN_TIMEOUT_SECONDS must be >= 1")
        if not 0 < self.load_wait_seconds < self.scan_timeout_seconds:
            raise ValidationError(
                "ACCESSIBILITY_LOAD_WAIT_SECONDS must be >= 1 and below "
                "ACCESSIBILITY_SCAN_TIMEOUT_SECONDS",
            )
        if self.max_nodes_per_rule < 1:
            raise ValidationError("ACCESSIBILITY_MAX_NODES_PER_RULE must be >= 1")
        if self.minimum_impact not in _IMPACTS:
            raise ValidationError(
                f"ACCESSIBILITY_MINIMUM_IMPACT must be one of {list(_IMPACTS)}",
            )
