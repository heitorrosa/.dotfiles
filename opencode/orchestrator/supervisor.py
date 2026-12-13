"""Lifecycle of the orchestrator sidecar: start, stop, status, reconcile.

Single instance is a named mutex; the daemon is spawned detached so it
survives the CLI that started it. The OpenCode service itself is external:
this supervisor probes and reconnects, it never owns it.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import state, windows

MUTEX_PREFIX = "Local\\opencode-orchestrator-"
START_TIMEOUT_S = 15.0
HEALTH_TIMEOUT_S = 1.0
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def mutex_name(board_hash: str) -> str:
    return MUTEX_PREFIX + board_hash


class Supervisor:
    def __init__(
        self,
        project_root: str | os.PathLike,
        board_root: str | os.PathLike | None = None,
        state_dir: str | os.PathLike | None = None,
        grace_s: float = 30.0,
        python: str | None = None,
        start_timeout: float = START_TIMEOUT_S,
    ):
        self.project_root = Path(project_root).resolve()
        self.board_root = Path(board_root or project_root).resolve()
        self.state_dir = Path(state_dir or (self.project_root / "state" / "orchestrator"))
        self.paths = state.StatePaths(self.state_dir, state.board_hash(self.board_root))
        self.grace_s = grace_s
        self.python = python or sys.executable
        self.start_timeout = start_timeout

    # -- probes --------------------------------------------------------------

    def health(self, status: dict | None = None, timeout: float = HEALTH_TIMEOUT_S) -> dict | None:
        status = status if status is not None else state.read_status(self.paths)
        port, token = status.get("port"), status.get("token")
        if not port or not token:
            return None
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/health",
            headers={"Authorization": f"Bearer {token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read() or b"{}")
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            return None

    def status(self) -> dict:
        """Recovered status; state is running, unhealthy, stale or stopped."""
        status = state.recover_stale(self.paths)
        if status.get("pid"):
            healthy = self.health(status)
            return dict(status, state="running" if healthy else "unhealthy", health=healthy)
        if status.get("state") not in ("stale",):
            return dict(status, state="stopped")
        return status

    def reconcile(self) -> dict:
        """Restart hook: stop an unhealthy daemon, clear stale state, report."""
        status = self.status()
        if status.get("state") == "unhealthy":
            state.append_journal(
                self.paths, {"event": "reconcile_unhealthy", "pid": status.get("pid")}
            )
            self.stop()
            status = self.status()
        return status

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> dict:
        """Spawn the daemon and wait for health; raises AlreadyRunning."""
        handle = windows.acquire_singleton(mutex_name(self.paths.board_hash))
        try:
            if self.status().get("state") == "running":
                raise windows.AlreadyRunning(self.paths.board_hash)
            self.paths.ensure()
            self.paths.logs.mkdir(parents=True, exist_ok=True)
        finally:
            # the daemon takes the singleton from here; holding it would make
            # the daemon refuse to start (documented exit code 3)
            windows.close_handle(handle)
        token = secrets.token_urlsafe(24)
        log_path = self.paths.logs / f"orchestrator-{self.paths.board_hash}.log"
        env = dict(os.environ, ORCHESTRATOR_TOKEN=token, PYTHONUNBUFFERED="1")
        command = [
            self.python, "-m", "orchestrator", "daemon",
            "--state-dir", str(self.state_dir),
            "--board-hash", self.paths.board_hash,
            # port 0: the daemon binds and reports the OS-chosen port, so no
            # probe-then-bind gap between picking and using a port
            "--port", "0",
            "--project", str(self.project_root),
            "--board-root", str(self.board_root),
        ]
        with open(log_path, "ab") as log:
            proc = subprocess.Popen(
                command,
                cwd=str(PACKAGE_ROOT),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=windows.detach_creation_flags(),
                env=env,
                close_fds=True,
            )
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            status = state.read_status(self.paths)
            if status.get("pid") and status.get("token") == token and self.health(status):
                # detached on purpose: nobody waits for this child, so mark
                # its Popen as reaped instead of leaking a ResourceWarning
                proc.returncode = 0
                state.append_journal(
                    self.paths,
                    {"event": "supervisor_started", "pid": status["pid"], "port": status["port"]},
                )
                return status
            if proc.poll() is not None:
                if proc.returncode == 3:  # daemon refused: singleton already held
                    raise windows.AlreadyRunning(self.paths.board_hash)
                raise RuntimeError(
                    f"orchestrator daemon exited with code {proc.returncode}; see {log_path}"
                )
            time.sleep(0.1)
        windows.terminate_tree_with_grace(proc.pid, grace_s=0)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise TimeoutError(
            f"orchestrator daemon not healthy within {self.start_timeout}s; see {log_path}"
        )

    def stop(self) -> dict:
        """Ask nicely (/stop plus control file), then kill the tree."""
        status = state.recover_stale(self.paths)
        pid = status.get("pid")
        expected = status.get("creation_time")
        state.write_control(self.paths, "stop")
        if pid:
            self._post_stop(status)

            def alive() -> bool:
                ident = windows.process_identity(int(pid))
                return ident is not None and (expected is None or ident[1] == expected)

            deadline = time.monotonic() + self.grace_s
            while time.monotonic() < deadline and alive():
                time.sleep(0.05)
            if alive():
                windows.terminate_tree_with_grace(int(pid), grace_s=0)
        state.clear_control(self.paths)
        stopped = dict(status, pid=None, state="stopped", stopped_at=state.utcnow())
        with state.FileLock(self.paths.lock):
            current = state.read_status(self.paths)
            if current.get("pid") not in (None, pid):
                return current  # a newer daemon owns the status file
            state.atomic_write_json(self.paths.status, stopped)
        state.append_journal(self.paths, {"event": "supervisor_stopped", "pid": pid})
        return stopped

    def _post_stop(self, status: dict) -> None:
        port, token = status.get("port"), status.get("token")
        if not port or not token:
            return
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/stop",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            data=b"{}",
        )
        try:
            urllib.request.urlopen(request, timeout=2).close()
        except (urllib.error.URLError, OSError):
            pass  # the control file is the fallback
