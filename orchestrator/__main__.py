"""Command line entry point: ``python -m orchestrator <command>``.

Exit codes: 0 ok, 1 not running / runtime error, 3 already running.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import daemon, windows
from .supervisor import Supervisor

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_ALREADY_RUNNING = 3


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project", default=os.getcwd(), help="project root (default: cwd)")
    parser.add_argument("--board-root", default=None, help="board root (default: project)")
    parser.add_argument("--state-dir", default=None, help="state dir (default: <project>/state/orchestrator)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orchestrator",
        description="OpenCode orchestrator sidecar: detached state daemon for one board root.",
    )
    sub = parser.add_subparsers(dest="command")

    start = sub.add_parser("start", help="start the sidecar daemon")
    _common(start)
    start.add_argument("--grace", type=float, default=30.0, help="graceful stop grace in seconds")
    start.add_argument("--start-timeout", type=float, default=15.0)

    stop = sub.add_parser("stop", help="stop the sidecar daemon")
    _common(stop)
    stop.add_argument("--grace", type=float, default=30.0, help="graceful stop grace in seconds")

    status = sub.add_parser("status", help="show sidecar status (exit 1 when not running)")
    _common(status)

    daemon_parser = sub.add_parser("daemon", help="run the daemon in the foreground (internal)")
    daemon_parser.add_argument("--state-dir", required=True)
    daemon_parser.add_argument("--board-hash", required=True)
    daemon_parser.add_argument("--port", type=int, required=True)
    daemon_parser.add_argument("--project", required=True)
    daemon_parser.add_argument("--board-root", required=True)
    daemon_parser.add_argument("--token", default=None, help="bearer token (default: $ORCHESTRATOR_TOKEN)")
    return parser


def _supervisor(args) -> Supervisor:
    return Supervisor(
        project_root=args.project,
        board_root=args.board_root,
        state_dir=args.state_dir,
        grace_s=getattr(args, "grace", 30.0),
        start_timeout=getattr(args, "start_timeout", 15.0),
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_ERROR

    if args.command == "start":
        supervisor = _supervisor(args)
        try:
            started = supervisor.start()
        except windows.AlreadyRunning:
            print("orchestrator: already running", file=sys.stderr)
            return EXIT_ALREADY_RUNNING
        except Exception as exc:  # noqa: BLE001 - CLI boundary
            print(f"orchestrator: start failed: {exc}", file=sys.stderr)
            return EXIT_ERROR
        print(json.dumps(started, indent=2, sort_keys=True))
        return EXIT_OK

    if args.command == "stop":
        supervisor = _supervisor(args)
        stopped = supervisor.stop()
        print(json.dumps(stopped, indent=2, sort_keys=True))
        return EXIT_OK

    if args.command == "status":
        supervisor = _supervisor(args)
        status = supervisor.status()
        print(json.dumps(status, indent=2, sort_keys=True))
        return EXIT_OK if status.get("state") == "running" else EXIT_ERROR

    if args.command == "daemon":
        token = args.token or os.environ.get("ORCHESTRATOR_TOKEN")
        if not token:
            print("orchestrator: daemon needs --token or $ORCHESTRATOR_TOKEN", file=sys.stderr)
            return EXIT_ERROR
        try:
            daemon.run(
                state_dir=args.state_dir,
                board_hash=args.board_hash,
                port=args.port,
                project=args.project,
                board_root=args.board_root,
                token=token,
            )
        except windows.AlreadyRunning:
            print("orchestrator: daemon already running", file=sys.stderr)
            return EXIT_ALREADY_RUNNING
        return EXIT_OK

    parser.error(f"unknown command {args.command}")
    return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
