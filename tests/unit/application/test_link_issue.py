"""Tests for link-status classification."""

from application.agent_services.link_issue import classify_link_result
from domain.value_objects.enums import Severity
from ports.outbound.results import LinkCheckResult


def _result(status: int, error_kind: str = "") -> LinkCheckResult:
    """Build a probe result."""
    return LinkCheckResult(
        source_url="https://example.com/",
        target_url="https://example.com/x",
        status_code=status,
        error_kind=error_kind,
        probe_method="GET",
    )


def test_404_and_410_are_confirmed_broken() -> None:
    """Final 404 and 410 are the confirmed-broken class."""
    for status in (404, 410):
        issue = classify_link_result(_result(status))
        assert issue is not None
        assert issue.classification == "broken"
        assert issue.severity is Severity.HIGH
        assert "Broken" in issue.title


def test_401_and_403_are_blocked_not_broken() -> None:
    """401/403 must not be titled as a confirmed broken link."""
    for status in (401, 403):
        issue = classify_link_result(_result(status))
        assert issue is not None
        assert issue.classification == "blocked"
        assert "Broken" not in issue.title


def test_other_link_classes_are_not_confirmed_broken() -> None:
    """405, 429, 0, 5xx, other 4xx, and policy deny stay distinct."""
    assert classify_link_result(_result(405)).classification == "method_not_allowed"
    assert classify_link_result(_result(429)).classification == "rate_limited"
    assert classify_link_result(_result(0, "network_failure")).classification == (
        "network_failure"
    )
    assert classify_link_result(_result(503)).classification == "server_error"
    assert classify_link_result(_result(400)).classification == "client_error"
    denied = classify_link_result(_result(0, "policy_denied"))
    assert denied.classification == "policy_denied"
    assert "Broken" not in denied.title


def test_successful_status_is_not_an_issue() -> None:
    """2xx/3xx finals are not findings."""
    assert classify_link_result(_result(200)) is None
    assert classify_link_result(_result(301)) is None
