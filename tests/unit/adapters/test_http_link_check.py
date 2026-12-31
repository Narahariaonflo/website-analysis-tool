"""Unit tests for HTTP link-check adapter."""

from __future__ import annotations

from io import BytesIO
from typing import Any, Dict, Optional
from urllib.error import HTTPError

from adapters.outbound.network.http_link_check import HttpLinkCheckAdapter
from domain.value_objects.operational import PolicyDecision


class AllowPolicy:
    """Allow all targets."""

    def evaluate(self, target_url: str) -> PolicyDecision:
        """Return allow."""
        return PolicyDecision(allowed=True, code="TARGET_ALLOWED")


class DenyPolicy:
    """Deny all targets."""

    def evaluate(self, target_url: str) -> PolicyDecision:
        """Return deny."""
        return PolicyDecision(allowed=False, code="DENIED")


class FakeResponse:
    """Minimal URL response double."""

    def __init__(
        self,
        status: int = 200,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.status = status
        self.headers = headers or {}

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def test_link_check_returns_zero_for_denied_target() -> None:
    """Denied targets must not be probed."""
    adapter = HttpLinkCheckAdapter(DenyPolicy(), timeout_seconds=1, max_redirects=1)
    result = adapter.check("https://example.com/", "https://evil.example/")
    assert result.status_code == 0
    assert result.error_kind == "policy_denied"
    assert result.probe_method == "NONE"


def test_link_check_reports_http_error_status() -> None:
    """HTTP errors should surface as status evidence."""

    def opener(request: Any, timeout: int) -> Any:
        raise HTTPError(
            url="https://example.com/missing",
            code=404,
            msg="missing",
            hdrs=None,
            fp=BytesIO(),
        )

    adapter = HttpLinkCheckAdapter(
        AllowPolicy(),
        timeout_seconds=1,
        max_redirects=1,
        opener_factory=lambda _deadline: opener,
    )
    result = adapter.check("https://example.com/", "https://example.com/missing")
    assert result.status_code == 404


def test_link_check_get_overrides_misleading_head_404() -> None:
    """A successful GET must override a HEAD 404 before confirmed-broken."""
    methods: list[str] = []

    def opener(request: Any, timeout: int) -> Any:
        methods.append(request.get_method())
        if request.get_method() == "HEAD":
            raise HTTPError(
                url="https://example.com/item",
                code=404,
                msg="missing",
                hdrs=None,
                fp=BytesIO(),
            )
        return FakeResponse(200)

    adapter = HttpLinkCheckAdapter(
        AllowPolicy(),
        timeout_seconds=1,
        max_redirects=1,
        opener_factory=lambda _deadline: opener,
    )
    result = adapter.check("https://example.com/", "https://example.com/item")
    assert methods == ["HEAD", "GET"]
    assert result.status_code == 200
    assert result.probe_method == "GET"


def test_link_check_get_overrides_head_405() -> None:
    """HEAD 405 then GET 200 is healthy, not method-not-allowed."""
    methods: list[str] = []

    def opener(request: Any, timeout: int) -> Any:
        methods.append(request.get_method())
        if request.get_method() == "HEAD":
            raise HTTPError(
                url="https://example.com/item",
                code=405,
                msg="method",
                hdrs=None,
                fp=BytesIO(),
            )
        return FakeResponse(200)

    adapter = HttpLinkCheckAdapter(
        AllowPolicy(),
        timeout_seconds=1,
        max_redirects=1,
        opener_factory=lambda _deadline: opener,
    )
    result = adapter.check("https://example.com/", "https://example.com/item")
    assert methods == ["HEAD", "GET"]
    assert result.status_code == 200


def test_link_check_confirms_404_on_final_get() -> None:
    """404/410 is confirmed only after GET sees the same gone status."""
    def opener(request: Any, timeout: int) -> Any:
        raise HTTPError(
            url="https://example.com/missing",
            code=404,
            msg="missing",
            hdrs=None,
            fp=BytesIO(),
        )

    adapter = HttpLinkCheckAdapter(
        AllowPolicy(),
        timeout_seconds=1,
        max_redirects=1,
        opener_factory=lambda _deadline: opener,
    )
    result = adapter.check("https://example.com/", "https://example.com/missing")
    assert result.status_code == 404
    assert result.probe_method == "GET"


def test_link_check_follows_redirect_chain() -> None:
    """Redirect responses should accumulate chain evidence."""
    calls = {"count": 0}

    def opener(request: Any, timeout: int) -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            return FakeResponse(302, {"Location": "https://example.com/final"})
        return FakeResponse(200)

    adapter = HttpLinkCheckAdapter(
        AllowPolicy(),
        timeout_seconds=1,
        max_redirects=2,
        opener_factory=lambda _deadline: opener,
    )
    result = adapter.check("https://example.com/", "https://example.com/start")
    assert result.status_code == 200
    assert result.redirect_chain[-1] == "https://example.com/final"
