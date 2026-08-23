"""Runtime CLI command parsing tests."""

from __future__ import annotations

from adapters.inbound.runtime.__main__ import build_parser


def test_runtime_parser_accepts_each_deployable_unit() -> None:
    """API, dispatcher, worker, retention, and migrate are distinct commands."""
    parser = build_parser()
    assert parser.parse_args(["api"]).command == "api"
    assert parser.parse_args(["api"]).reload is False
    assert parser.parse_args(["api", "--reload"]).reload is True
    dispatcher = parser.parse_args(["dispatcher"])
    assert dispatcher.command == "dispatcher"
    assert dispatcher.poll_seconds == 0
    looping = parser.parse_args(["dispatcher", "--poll-seconds", "2"])
    assert looping.poll_seconds == 2
    assert parser.parse_args(["retention"]).command == "retention"
    assert parser.parse_args(["migrate"]).command == "migrate"
    worker = parser.parse_args(
        ["worker", "--tenant-id", "tenant-a", "--run-id", "run-1"],
    )
    assert worker.command == "worker"
    assert worker.tenant_id == "tenant-a"
    assert worker.run_id == "run-1"
