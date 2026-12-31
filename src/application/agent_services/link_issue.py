"""Classify link-check outcomes without treating every error as a broken link."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.value_objects.enums import Severity
from ports.outbound.results import LinkCheckResult


@dataclass(frozen=True)
class LinkIssue:
    """One classified link problem for finding construction."""

    classification: str
    title: str
    description: str
    severity: Severity
    signal: str


def classify_link_result(result: LinkCheckResult) -> Optional[LinkIssue]:
    """Map a final probe result to a finding class, or None when healthy."""
    if result.error_kind == "policy_denied":
        return LinkIssue(
            classification="policy_denied",
            title="Link skipped by target policy",
            description="The linked URL was not probed because it is outside target policy.",
            severity=Severity.INFO,
            signal="policy_denied",
        )
    code = result.status_code
    if result.error_kind == "network_failure" or code == 0:
        return LinkIssue(
            classification="network_failure",
            title="Link probe network failure",
            description="The linked URL could not be reached; this is not a confirmed broken link.",
            severity=Severity.MEDIUM,
            signal="network_failure",
        )
    if 200 <= code < 400:
        return None
    if code in {404, 410}:
        return LinkIssue(
            classification="broken",
            title="Broken link detected",
            description="A linked URL returned a final gone status after redirects.",
            severity=Severity.HIGH,
            signal="broken",
        )
    if code in {401, 403}:
        return LinkIssue(
            classification="blocked",
            title="Linked URL blocked",
            description="A linked URL returned a client authorization or forbid status.",
            severity=Severity.MEDIUM,
            signal="blocked",
        )
    if code == 405:
        return LinkIssue(
            classification="method_not_allowed",
            title="Linked URL method not allowed",
            description="The probe method is not allowed; this is not a confirmed broken link.",
            severity=Severity.LOW,
            signal="method_not_allowed",
        )
    if code == 429:
        return LinkIssue(
            classification="rate_limited",
            title="Linked URL rate limited",
            description="A linked URL returned too-many-requests; this is not a confirmed broken link.",
            severity=Severity.MEDIUM,
            signal="rate_limited",
        )
    if 500 <= code <= 599:
        return LinkIssue(
            classification="server_error",
            title="Linked URL server error",
            description="A linked URL returned a server error; this is not a confirmed gone resource.",
            severity=Severity.HIGH,
            signal="server_error",
        )
    if 400 <= code <= 499:
        return LinkIssue(
            classification="client_error",
            title="Linked URL client error",
            description="A linked URL returned a client error that is not a confirmed broken link.",
            severity=Severity.MEDIUM,
            signal="client_error",
        )
    return LinkIssue(
        classification="network_failure",
        title="Link probe network failure",
        description="The linked URL returned an unclassifiable status.",
        severity=Severity.MEDIUM,
        signal="network_failure",
    )
