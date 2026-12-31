"""Bounded page fan-out whose running tasks finish before a failure propagates."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, List, Mapping, Sequence, TypeVar

from ports.outbound.logger import StructuredLoggerPort

Item = TypeVar("Item")


async def run_bounded_until_failure(
    items: Sequence[Item],
    worker: Callable[[Item], Awaitable[None]],
    limit: int,
    logger: StructuredLoggerPort,
    log_context: Mapping[str, str],
) -> None:
    """Run `worker` over `items`, at most `limit` at once, then raise the first failure.

    No item starts after a failure, and running items are awaited rather than
    cancelled, so the caller can release the shared browser once this returns.
    """
    semaphore = asyncio.Semaphore(limit)
    failures: List[Exception] = []

    async def _bounded(item: Item) -> None:
        async with semaphore:
            if failures:
                return
            try:
                await worker(item)
            except Exception as exc:
                failures.append(exc)
                logger.error(
                    "inspection_batch.page_task_failed",
                    {
                        **log_context,
                        "cause_type": type(exc).__name__,
                        "cause_message": str(exc),
                    },
                )

    await asyncio.gather(*(_bounded(item) for item in items))
    if failures:
        raise failures[0]
