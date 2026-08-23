"""In-memory S17 metrics adapter for local, test, and assertion use."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Optional, Tuple

from domain.exceptions.errors import ValidationError


_ALLOWED_DIMENSIONS = frozenset(
    {
        "environment",
        "tenant_id",
        "scan_run_id",
        "agent_name",
        "outcome",
        "policy_code",
        "budget_code",
        "resource",
    },
)
_FORBIDDEN_FRAGMENTS = frozenset(
    {"authorization", "cookie", "credential", "password", "secret", "token"},
)
_ALLOWED_NAMES = frozenset(
    {
        "analysis_run.outcome",
        "analysis_run.duration_ms",
        "agent.outcome",
        "agent.duration_ms",
        "policy.denied",
        "budget.denied",
        "budget.exhausted",
        "dispatch.claimed",
        "dispatch.queue_depth",
        "dispatch.active_runs",
        "retention.deleted",
    },
)


@dataclass(frozen=True)
class MetricSample:
    """One sanitized metric sample."""

    name: str
    value: float
    dimensions: Tuple[Tuple[str, str], ...]


class InMemoryMetricsAdapter:
    """Record bounded run/agent/policy/budget metrics without backends."""

    def __init__(self, environment: str) -> None:
        """Store environment dimension applied to every sample."""
        if not environment.strip():
            raise ValidationError("metrics environment must not be empty")
        self._environment = environment
        self.samples: List[MetricSample] = []

    def increment(
        self,
        name: str,
        value: float = 1.0,
        dimensions: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Increment a named counter with bounded dimensions."""
        self._record(name, value, dimensions)

    def observe(
        self,
        name: str,
        value: float,
        dimensions: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Record a named observation with bounded dimensions."""
        self._record(name, value, dimensions)

    def _record(
        self,
        name: str,
        value: float,
        dimensions: Optional[Mapping[str, str]],
    ) -> None:
        """Validate, sanitize, and retain one sample."""
        if name not in _ALLOWED_NAMES:
            raise ValidationError(f"unsupported metric name: {name}")
        if value < 0:
            raise ValidationError("metric values must be non-negative")
        merged = {"environment": self._environment, **dict(dimensions or {})}
        sanitized: dict[str, str] = {}
        for key, raw in merged.items():
            lowered = key.lower()
            if key not in _ALLOWED_DIMENSIONS:
                continue
            if any(fragment in lowered for fragment in _FORBIDDEN_FRAGMENTS):
                continue
            sanitized[key] = str(raw)
        self.samples.append(
            MetricSample(
                name=name,
                value=value,
                dimensions=tuple(sorted(sanitized.items())),
            ),
        )

    def render_prometheus(self) -> str:
        """Render recorded samples as Prometheus text."""
        lines = ["# ORCA operational metrics"]
        for sample in self.samples:
            labels = ",".join(
                f'{key}="{value}"' for key, value in sample.dimensions
            )
            metric = sample.name.replace(".", "_")
            if labels:
                lines.append(f"{metric}{{{labels}}} {sample.value}")
            else:
                lines.append(f"{metric} {sample.value}")
        return "\n".join(lines) + "\n"
