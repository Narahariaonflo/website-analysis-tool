"""Bounded retry helper for classified outbound failures."""

from __future__ import annotations

import random
import time
from typing import Awaitable, Callable, Optional, TypeVar

from domain.value_objects.operational import RetryPolicy
from ports.outbound.errors import OutboundOperationError


T = TypeVar("T")


def retry_delay_seconds(
    policy: RetryPolicy,
    attempt: int,
    rng: Callable[[], float] = random.random,
) -> float:
    """Return exponential backoff with jitter for one retry wait."""
    delay_ms = min(
        policy.max_delay_ms,
        int(policy.base_delay_ms * (2**attempt)),
    )
    jitter = delay_ms * policy.jitter_ratio * rng()
    return (delay_ms + jitter) / 1000.0


def retry_operation(
    operation: Callable[[], T],
    policy: RetryPolicy,
    sleeper: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
    deadline_reached: Optional[Callable[[], bool]] = None,
) -> T:
    """Retry only outbound failures explicitly marked retryable."""
    attempt = 0
    while True:
        try:
            return operation()
        except OutboundOperationError as exc:
            _raise_if_exhausted(exc, attempt, policy, deadline_reached)
            sleeper(retry_delay_seconds(policy, attempt, rng))
            attempt += 1


async def retry_async_operation(
    operation: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    sleeper: Callable[[float], Awaitable[None]],
    rng: Callable[[], float] = random.random,
    deadline_reached: Optional[Callable[[], bool]] = None,
) -> T:
    """Async counterpart of retry_operation; does not block the event loop."""
    attempt = 0
    while True:
        try:
            return await operation()
        except OutboundOperationError as exc:
            _raise_if_exhausted(exc, attempt, policy, deadline_reached)
            await sleeper(retry_delay_seconds(policy, attempt, rng))
            attempt += 1


def _raise_if_exhausted(
    exc: OutboundOperationError,
    attempt: int,
    policy: RetryPolicy,
    deadline_reached: Optional[Callable[[], bool]],
) -> None:
    """Raise the original error, or a non-retryable deadline error."""
    if deadline_reached is not None and deadline_reached():
        raise OutboundOperationError(
            "DEADLINE_EXCEEDED",
            False,
            cause_type=exc.cause_type or type(exc).__name__,
            cause_message=exc.cause_message or str(exc),
            stage=exc.stage,
            attempt=exc.attempt,
        ) from exc
    if not exc.retryable or attempt >= policy.max_retries:
        raise
