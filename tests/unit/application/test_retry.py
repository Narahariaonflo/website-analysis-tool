"""Unit tests for bounded retry helper."""

import asyncio

from domain.value_objects.operational import RetryPolicy
from application.resilience.retry import retry_async_operation, retry_operation
from ports.outbound.errors import OutboundOperationError
import pytest


def test_retry_operation_retries_retryable_failures() -> None:
    """Retryable outbound failures should be retried within policy bounds."""
    attempts = {"count": 0}
    sleeps: list[float] = []

    def operation() -> str:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise OutboundOperationError("TEMP", True)
        return "ok"

    result = retry_operation(
        operation,
        RetryPolicy(max_retries=2, base_delay_ms=10, max_delay_ms=20, jitter_ratio=0.0),
        sleeper=sleeps.append,
        rng=lambda: 0.0,
    )

    assert result == "ok"
    assert attempts["count"] == 3
    assert sleeps == [0.01, 0.02]


def test_retry_operation_does_not_retry_permanent_failures() -> None:
    """Permanent outbound failures should fail immediately."""
    with pytest.raises(OutboundOperationError, match="PERM"):
        retry_operation(
            lambda: (_ for _ in ()).throw(OutboundOperationError("PERM", False)),
            RetryPolicy(max_retries=3, base_delay_ms=10, max_delay_ms=10, jitter_ratio=0),
            sleeper=lambda _: None,
        )


def test_retry_async_operation_uses_backoff_and_deadline() -> None:
    """Async retries sleep with policy delay and stop when the deadline hits."""
    attempts = {"count": 0}
    sleeps: list[float] = []

    async def operation() -> str:
        attempts["count"] += 1
        raise OutboundOperationError("TEMP", True)

    async def sleeper(delay: float) -> None:
        sleeps.append(delay)

    async def _run() -> None:
        with pytest.raises(OutboundOperationError) as exc:
            await retry_async_operation(
                operation,
                RetryPolicy(
                    max_retries=3,
                    base_delay_ms=10,
                    max_delay_ms=20,
                    jitter_ratio=0.0,
                ),
                sleeper=sleeper,
                rng=lambda: 0.0,
                deadline_reached=lambda: attempts["count"] >= 2,
            )
        assert exc.value.code == "DEADLINE_EXCEEDED"
        assert exc.value.retryable is False

    asyncio.run(_run())
    assert attempts["count"] == 2
    assert sleeps == [0.01]
