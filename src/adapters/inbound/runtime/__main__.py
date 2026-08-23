"""Runtime unit commands: api, dispatcher, worker, retention, migrate."""

from __future__ import annotations

import argparse
import os
import sys
import time
from uuid import uuid4

from adapters.outbound.postgres.migrate import main as migrate_main
from bootstrap.container import Container


def _run_dispatcher(container: Container, worker_id: str, poll_seconds: int) -> int:
    """Claim once, or poll the durable queue until the process is stopped."""
    container.dispatch_queued_runs.execute(worker_id=worker_id)
    if poll_seconds <= 0:
        return 0
    while True:
        time.sleep(poll_seconds)
        container.dispatch_queued_runs.execute(worker_id=worker_id)


def build_parser() -> argparse.ArgumentParser:
    """Build the runtime command parser."""
    parser = argparse.ArgumentParser(prog="orca-runtime")
    sub = parser.add_subparsers(dest="command", required=True)
    api = sub.add_parser("api", help="serve the HTTP API")
    api.add_argument(
        "--reload",
        action="store_true",
        help="reload the API process when application source changes",
    )
    dispatcher = sub.add_parser(
        "dispatcher",
        help="claim queued runs and launch workers",
    )
    dispatcher.add_argument(
        "--poll-seconds",
        type=int,
        default=0,
        help="when > 0, poll the queue forever at this interval",
    )
    worker = sub.add_parser("worker", help="process one claimed run")
    worker.add_argument("--tenant-id", required=True)
    worker.add_argument("--run-id", required=True)
    worker.add_argument("--worker-id", default="")
    sub.add_parser("retention", help="expire artifacts and metadata")
    sub.add_parser("migrate", help="apply forward-only PostgreSQL migrations")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Dispatch a single runtime unit command."""
    args = build_parser().parse_args(argv)
    if args.command == "migrate":
        migrate_main()
        return 0
    container = Container.build()
    worker_id = os.environ.get("WORKER_ID") or str(uuid4())
    if args.command == "api":
        import uvicorn

        uvicorn.run(
            "adapters.inbound.api.app:app",
            host=os.environ.get("API_HOST", "0.0.0.0"),
            port=int(os.environ.get("API_PORT", "8000")),
            reload=args.reload,
            reload_dirs=["src"] if args.reload else None,
        )
        return 0
    if args.command == "dispatcher":
        return _run_dispatcher(container, worker_id, args.poll_seconds)
    if args.command == "worker":
        owner = args.worker_id or worker_id
        container.run_scan_worker.execute(args.tenant_id, args.run_id, owner)
        return 0
    if args.command == "retention":
        container.expire_retained_data.execute()
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
