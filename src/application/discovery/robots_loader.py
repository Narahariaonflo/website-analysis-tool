"""Fetch and interpret robots.txt for one seed origin."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from application.discovery import limitations
from application.discovery.robots_rules import DEFAULT_MAX_RULES, RobotsRules
from application.resilience.deadline import Deadline, DeadlineExceededError
from ports.outbound.document_fetch import (
    TARGET_DENIED,
    DocumentFetchPort,
    FetchedDocument,
)
from ports.outbound.errors import OutboundOperationError
from ports.outbound.logger import StructuredLoggerPort


@dataclass(frozen=True)
class RobotsOutcome:
    """Parsed rules, or ``reachable=False`` when they could not be retrieved."""

    rules: RobotsRules = RobotsRules()
    reachable: bool = True
    limitations: Tuple[str, ...] = ()


class RobotsLoader:
    """Apply RFC 9309 status handling to the robots.txt response."""

    def __init__(
        self,
        fetcher: DocumentFetchPort,
        user_agent: str,
        max_bytes: int,
        logger: StructuredLoggerPort,
        max_rules: int = DEFAULT_MAX_RULES,
    ) -> None:
        """Store the fetcher, matching agent, and size limits."""
        self._fetcher = fetcher
        self._user_agent = user_agent
        self._max_bytes = max_bytes
        self._logger = logger
        self._max_rules = max_rules

    def load(
        self,
        seed_url: str,
        deadline: Optional[Deadline] = None,
    ) -> RobotsOutcome:
        """Return rules for the seed origin; a 4xx means there are none."""
        parts = urlsplit(seed_url)
        url = urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))

        def _fetch() -> FetchedDocument:
            # RFC 9309 follows redirects across hosts; Target Policy still applies.
            return self._fetcher.fetch(
                url,
                self._max_bytes,
                lambda _target: True,
                deadline,
            )

        try:
            document = _fetch() if deadline is None else deadline.call(_fetch)
        except DeadlineExceededError:
            return RobotsOutcome(
                reachable=False,
                limitations=(limitations.PLANNING_TIMEOUT,),
            )
        except OutboundOperationError as exc:
            if deadline is not None and deadline.expired():
                return RobotsOutcome(
                    reachable=False,
                    limitations=(limitations.PLANNING_TIMEOUT,),
                )
            code = (
                limitations.ROBOTS_TXT_BLOCKED
                if exc.code == TARGET_DENIED
                else limitations.ROBOTS_TXT_UNREACHABLE
            )
            self._logger.warning(
                "crawl.robots_unavailable",
                {"page_url": url, "reason": exc.code},
            )
            return RobotsOutcome(reachable=False, limitations=(code,))
        if not document.ok:
            return RobotsOutcome()
        body = document.body
        if document.truncated:
            # A cut line could turn "Disallow: /private" into "Disallow: /".
            body = body[: max(body.rfind(b"\n"), body.rfind(b"\r")) + 1]
        text = body.decode("utf-8", errors="replace")
        rules = RobotsRules.parse(text, self._user_agent, self._max_rules)
        cut = document.truncated or rules.truncated
        return RobotsOutcome(
            rules=rules,
            limitations=(limitations.ROBOTS_TXT_TRUNCATED,) if cut else (),
        )
