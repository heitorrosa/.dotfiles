"""HTTP sidecar daemon: 127.0.0.1 only, bearer token on every route.

Routes: GET /health, GET /status, POST /stop. Nothing else auto-starts; the
control file ("stop") is polled so an unreachable HTTP endpoint still stops it.
"""

from __future__ import annotations

import hmac
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import state, windows
from .supervisor import mutex_name


class Daemon:
    def __init__(
        self,
        state_dir: str | os.PathLike,
        board_hash: str,
        port: int,
        project: str | os.PathLike,
        board_root: str | os.PathLike,
        token: str,
        control_poll_s: float = 0.25,
    ):
        self.paths = state.StatePaths(Path(state_dir), board_hash)
        self.port = int(port)
        self.project = Path(project).resolve()
        self.board_root = Path(board_root).resolve()
        self.token = token
        self.started_at = state.utcnow()
        self.control_poll_s = control_poll_s
        self._mutex: int | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._stop_lock = threading.Lock()
        self._stopping = False

    # -- lifecycle -----------------------------------------------------------

    def acquire_singleton(self) -> None:
        """Take the singleton mutex; raises AlreadyRunning when it is held."""
        self._mutex = windows.acquire_singleton(mutex_name(self.paths.board_hash))

    def write_running_status(self) -> dict:
        ident = windows.process_identity(os.getpid())
        status = {
            "pid": os.getpid(),
            "creation_time": ident[1] if ident else None,
            "port": self.port,
            "token": self.token,
            "project": str(self.project),
            "board_root": str(self.board_root),
            "board_hash": self.paths.board_hash,
            "state": "running",
            "started_at": self.started_at,
            "url": f"http://127.0.0.1:{self.port}",
        }
        state.write_status(self.paths, status)
        state.append_journal(
            self.paths,
            {"event": "daemon_started", "pid": os.getpid(), "port": self.port},
        )
        return status

    def write_stopped_status(self) -> None:
        current = state.read_status(self.paths)
        if current.get("pid") not in (None, os.getpid()):
            return
        stopped = dict(
            current, pid=None, state="stopped", stopped_at=state.utcnow()
        )
        state.write_status(self.paths, stopped)
        state.append_journal(
            self.paths, {"event": "daemon_stopped", "pid": os.getpid()}
        )

    def trigger_stop(self) -> None:
        with self._stop_lock:
            if self._stopping:
                return
            self._stopping = True
        threading.Thread(target=self._shutdown_http, name="orchestrator-shutdown", daemon=True).start()

    def _shutdown_http(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()

    def watch_control_file(self) -> None:
        while not self._stopping:
            if state.read_control(self.paths) == "stop":
                self.trigger_stop()
                return
            time.sleep(self.control_poll_s)

    def serve(self) -> None:
        self.acquire_singleton()
        try:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), handler_for(self))
            self._httpd.daemon_threads = True
            # port 0 lets the OS choose atomically; publish the port it chose
            self.port = self._httpd.server_address[1]
            self.write_running_status()
            threading.Thread(target=self.watch_control_file, daemon=True, name="orchestrator-control").start()
            self._httpd.serve_forever(poll_interval=0.1)
        finally:
            if self._httpd is not None:
                self._httpd.server_close()
                self._httpd = None
            self.write_stopped_status()
            windows.close_handle(self._mutex)
            self._mutex = None

    # -- payloads ------------------------------------------------------------

    def health_payload(self) -> dict:
        return {
            "status": "ok",
            "pid": os.getpid(),
            "project": str(self.project),
            "board_root": str(self.board_root),
            "started_at": self.started_at,
        }

    def status_payload(self) -> dict:
        return {
            "daemon": self.health_payload(),
            "status": state.read_status(self.paths),
        }


def handler_for(daemon: Daemon):
    """Bind a request handler class to one daemon instance."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "OrchestratorSidecar/0.1"

        def log_message(self, *args) -> None:  # keep the log file clean
            pass

        def _send(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, sort_keys=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            header = self.headers.get("Authorization", "")
            return hmac.compare_digest(header, f"Bearer {daemon.token}")

        def _path(self) -> str:
            return urllib.parse.urlsplit(self.path).path

        def do_GET(self) -> None:
            if not self._authorized():
                return self._send(401, {"error": "unauthorized"})
            path = self._path()
            if path == "/health":
                return self._send(200, daemon.health_payload())
            if path == "/status":
                return self._send(200, daemon.status_payload())
            return self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._authorized():
                return self._send(401, {"error": "unauthorized"})
            if self._path() == "/stop":
                self._send(200, {"stopping": True})
                daemon.trigger_stop()
                return
            return self._send(404, {"error": "not found"})

    return Handler


def run(
    state_dir: str | os.PathLike,
    board_hash: str,
    port: int,
    project: str | os.PathLike,
    board_root: str | os.PathLike,
    token: str,
) -> None:
    Daemon(state_dir, board_hash, port, project, board_root, token).serve()
