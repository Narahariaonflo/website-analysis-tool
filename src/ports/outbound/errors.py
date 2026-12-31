"""Provider-independent outbound operation failures."""

from __future__ import annotations

from typing import Any, Mapping, Optional


class OutboundOperationError(Exception):
    """Classified adapter failure safe for orchestration decisions."""

    def __init__(
        self,
        code: str,
        retryable: bool,
        *,
        cause_type: Optional[str] = None,
        cause_message: Optional[str] = None,
        stage: Optional[str] = None,
        attempt: Optional[int] = None,
        traceback_text: Optional[str] = None,
        browser_connected: Optional[bool] = None,
        context_state: Optional[str] = None,
        elapsed_ms: Optional[float] = None,
        active_captures: Optional[int] = None,
        configured_concurrency: Optional[int] = None,
    ) -> None:
        """Store a machine code, retry flag, and optional provider detail."""
        detail = code
        if cause_type or cause_message:
            detail = f"{code}:{cause_type or ''}:{cause_message or ''}"
        super().__init__(detail)
        self.code = code
        self.retryable = retryable
        self.cause_type = cause_type
        self.cause_message = cause_message
        self.stage = stage
        self.attempt = attempt
        self.traceback_text = traceback_text
        self.browser_connected = browser_connected
        self.context_state = context_state
        self.elapsed_ms = elapsed_ms
        self.active_captures = active_captures
        self.configured_concurrency = configured_concurrency

    def describe(self) -> str:
        """Return a log/domain string that is not only the machine code."""
        return str(self)

    def to_log_context(self) -> Mapping[str, Any]:
        """Fields for structured capture-failure logs."""
        return {
            "code": self.code,
            "cause_type": self.cause_type,
            "cause_message": self.cause_message,
            "stage": self.stage,
            "attempt": self.attempt,
            "traceback": self.traceback_text,
            "browser_connected": self.browser_connected,
            "context_state": self.context_state,
            "elapsed_ms": self.elapsed_ms,
            "active_captures": self.active_captures,
            "configured_concurrency": self.configured_concurrency,
        }
