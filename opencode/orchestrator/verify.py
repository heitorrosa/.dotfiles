"""Verification gate for a research result package.

The gate runs the package's own checks as subprocesses with the package as
their working directory::

    python scripts/check_contract.py
    python verify.py
    python scripts/check_lean.py

The gate is green only when every command exits 0. On Windows each child is
assigned to a Job Object, so a timeout kills the whole process tree rather
than only the direct child. A done verdict additionally needs an APPROVED
review from a session that is not the worker's own session.

Stdlib only; no LLM calls.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import windows

DEFAULT_TIMEOUT = 600.0
DEFAULT_TAIL_LINES = 20

# (name, argv); run in order with the package directory as cwd
DEFAULT_GATE_COMMANDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("contract", (sys.executable, "scripts/check_contract.py")),
    ("verify", (sys.executable, "verify.py")),
    ("lean", (sys.executable, "scripts/check_lean.py")),
)


def _tail(text: str, lines: int) -> str:
    rows = (text or "").splitlines()
    return "\n".join(rows[-lines:]) if lines > 0 else ""


def run_command(
    package: str | Path,
    name: str,
    argv: Sequence[str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    tail_lines: int = DEFAULT_TAIL_LINES,
) -> dict[str, Any]:
    """Run one gate command in ``package``; never raises for a failing command.

    Returns ``{name, command, exit_code, timed_out, tail}``. ``exit_code`` is
    None when the command could not even start (missing script or
    interpreter); ``tail`` then holds the error text.
    """
    package = Path(package)
    job: int | None = None
    if windows.IS_WINDOWS:
        try:
            job = windows.create_job()
        except OSError:
            job = None  # restricted sandbox: fall back to killing the child only
    try:
        try:
            process = subprocess.Popen(
                [str(item) for item in argv],
                cwd=str(package),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            return {
                "name": name,
                "command": [str(item) for item in argv],
                "exit_code": None,
                "timed_out": False,
                "tail": f"{type(exc).__name__}: {exc}",
            }
        if job is not None:
            try:
                windows.assign_process(job, process.pid)
            except OSError:
                # already inside another job (some CI runners): keep running,
                # a timeout then falls back to killing the direct child
                windows.close_handle(job)
                job = None
        timed_out = False
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if job is not None:
                try:
                    windows.terminate_job(job)
                except OSError:
                    process.kill()
            else:
                process.kill()
            output, _ = process.communicate()
        return {
            "name": name,
            "command": [str(item) for item in argv],
            "exit_code": process.returncode,
            "timed_out": timed_out,
            "tail": _tail(output or "", tail_lines),
        }
    finally:
        if job is not None:
            windows.close_handle(job)


def run_gate(
    package: str | Path,
    commands: Sequence[tuple[str, Sequence[str]]] | None = None,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    tail_lines: int = DEFAULT_TAIL_LINES,
) -> dict[str, Any]:
    """Run every gate command; green only when all of them exit 0.

    Returns ``{package, green, failed, commands}`` where ``failed`` names the
    first command that was not green and ``commands`` holds one result per
    command (see :func:`run_command`).
    """
    results = [
        run_command(package, name, argv, timeout=timeout, tail_lines=tail_lines)
        for name, argv in (commands if commands is not None else DEFAULT_GATE_COMMANDS)
    ]
    failed = next((item for item in results if item["exit_code"] != 0), None)
    return {
        "package": str(package),
        "green": failed is None,
        "failed": failed["name"] if failed else None,
        "commands": results,
    }


def done_allowed(
    gate: Mapping[str, Any] | None,
    review_verdict: str | None,
    worker_session: str | None,
    reviewer_session: str | None,
) -> bool:
    """A done verdict needs a green gate and a distinct APPROVED review."""
    if not gate or not gate.get("green"):
        return False
    if review_verdict != "APPROVED":
        return False
    return bool(reviewer_session) and reviewer_session != worker_session
