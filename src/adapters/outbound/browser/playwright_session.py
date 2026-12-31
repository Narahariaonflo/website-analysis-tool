"""Playwright session teardown and liveness helpers."""

from __future__ import annotations

import asyncio
import threading
import traceback
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from ports.outbound.logger import StructuredLoggerPort


@dataclass
class RunSlot:
    """Event-loop-bound browser state owned by exactly one run."""

    loop: asyncio.AbstractEventLoop
    lock: asyncio.Lock
    context_limiter: asyncio.Semaphore
    session: Optional[Tuple[Any, Any]] = None
    restarts: int = 0
    active_captures: int = 0


SlotKey = Tuple[str, int]


class RunSlotRegistry:
    """Thread-safe slots keyed by (run_id, event loop) so no worker touches another's Chromium."""

    def __init__(self, max_browser_contexts: int, logger: StructuredLoggerPort) -> None:
        """Store the per-worker context cap and the teardown logger."""
        self._max_browser_contexts = max_browser_contexts
        self._logger = logger
        self._guard = threading.Lock()
        self._slots: Dict[SlotKey, RunSlot] = {}

    @staticmethod
    def _key(run_id: str, loop: asyncio.AbstractEventLoop) -> SlotKey:
        """Return the slot key; the slot holds the loop so its id stays unique."""
        return (run_id, id(loop))

    def acquire(self, run_id: str) -> RunSlot:
        """Return the running loop's slot for this run, creating it on first use."""
        loop = asyncio.get_running_loop()
        key = self._key(run_id, loop)
        with self._guard:
            self._warn_and_drop_abandoned()
            slot = self._slots.get(key)
            if slot is None:
                slot = RunSlot(
                    loop=loop,
                    lock=asyncio.Lock(),
                    context_limiter=asyncio.Semaphore(self._max_browser_contexts),
                )
                self._slots[key] = slot
            return slot

    def get(self, run_id: str) -> Optional[RunSlot]:
        """Return the running loop's slot without creating one."""
        key = self._key(run_id, asyncio.get_running_loop())
        with self._guard:
            return self._slots.get(key)

    def release(self, run_id: str) -> Optional[RunSlot]:
        """Remove and return the running loop's slot; other workers' slots stay."""
        key = self._key(run_id, asyncio.get_running_loop())
        with self._guard:
            return self._slots.pop(key, None)

    def _warn_and_drop_abandoned(self) -> None:
        """Report slots whose loop closed without close_run; their Chromium cannot be reached."""
        abandoned = [key for key, slot in self._slots.items() if slot.loop.is_closed()]
        for key in abandoned:
            slot = self._slots.pop(key)
            self._logger.warning(
                "browser_session.abandoned_loop_slot",
                {
                    "scan_run_id": key[0],
                    "had_session": slot.session is not None,
                    "restarts": slot.restarts,
                },
            )

    def active_captures(self, run_id: str) -> int:
        """Return the running loop's in-flight captures for diagnostics."""
        slot = self.get(run_id)
        return slot.active_captures if slot is not None else 0


async def stop_session(session: Tuple[Any, Any], logger: StructuredLoggerPort) -> None:
    """Close a Playwright Chromium pair and record teardown failures."""
    playwright, browser = session
    try:
        await browser.close()
    except Exception as exc:
        logger.warning(
            "browser_session.browser_close_failed",
            {
                "cause_type": type(exc).__name__,
                "cause_message": str(exc),
                "traceback": traceback.format_exc(),
            },
        )
    await stop_driver(playwright, logger)


async def stop_driver(playwright: Any, logger: StructuredLoggerPort) -> None:
    """Stop the Playwright driver process; a failure is logged, not raised."""
    try:
        await playwright.stop()
    except Exception as exc:
        logger.warning(
            "browser_session.playwright_stop_failed",
            {
                "cause_type": type(exc).__name__,
                "cause_message": str(exc),
                "traceback": traceback.format_exc(),
            },
        )


def browser_connected(browser: Any) -> Optional[bool]:
    """Read Playwright browser.is_connected() when present."""
    if browser is None:
        return None
    getter = getattr(browser, "is_connected", None)
    if getter is None:
        return None
    try:
        return bool(getter() if callable(getter) else getter)
    except Exception:
        return None


def context_state(context: Any) -> Optional[str]:
    """Best-effort context liveness string."""
    if context is None:
        return "absent"
    if getattr(context, "pages", None) is None:
        return "present"
    return "present"
