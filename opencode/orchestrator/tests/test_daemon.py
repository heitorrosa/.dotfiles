"""HTTP surface tests for the sidecar daemon (auth, routes, control file)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from orchestrator import state, windows
from orchestrator.daemon import Daemon
from orchestrator.supervisor import Supervisor, mutex_name

REPO = Path(__file__).resolve().parents[2]


class DaemonHTTPTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.board_root = self.root / "board"
        self.board_root.mkdir()
        self.sup = Supervisor(
            project_root=REPO,
            board_root=self.board_root,
            state_dir=self.root / "state",
            grace_s=5,
            start_timeout=20,
        )
        self.started = self.sup.start()
        self.port = self.started["port"]
        self.token = self.started["token"]

    def tearDown(self):
        try:
            self.sup.stop()
        except Exception:  # noqa: BLE001 - never mask the test failure
            pass
        self._tmp.cleanup()

    def _request(self, path: str, token: str | None = None, method: str = "GET"):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", headers=headers, method=method, data=b"{}" if method == "POST" else None
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def _wait_dead(self, pid: int, timeout: float = 15) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not windows.is_pid_alive(pid):
                return True
            time.sleep(0.05)
        return not windows.is_pid_alive(pid)

    def test_auth_routes_and_stop(self):
        code, _ = self._request("/health")
        self.assertEqual(code, 401)
        code, _ = self._request("/health", token="wrong")
        self.assertEqual(code, 401)

        code, health = self._request("/health", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["pid"], self.started["pid"])
        self.assertEqual(health["project"], str(REPO))

        code, status = self._request("/status", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(status["daemon"]["pid"], self.started["pid"])
        self.assertEqual(status["status"]["pid"], self.started["pid"])

        code, _ = self._request("/nope", token=self.token)
        self.assertEqual(code, 404)
        code, _ = self._request("/stop", token=self.token, method="GET")
        self.assertEqual(code, 404)

        code, body = self._request("/stop", token=self.token, method="POST")
        self.assertEqual(code, 200)
        self.assertTrue(body["stopping"])
        self.assertTrue(self._wait_dead(self.started["pid"]))

    def test_control_file_stops_daemon(self):
        pid = self.started["pid"]
        self.sup.paths.control.write_text("stop\n", encoding="utf-8")
        self.assertTrue(self._wait_dead(pid))


class DaemonSingletonTests(unittest.TestCase):
    @unittest.skipUnless(windows.IS_WINDOWS, "named mutexes require Windows")
    def test_daemon_refuses_to_start_when_singleton_held(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            board_hash = "singleton-test"
            handle = windows.acquire_singleton(mutex_name(board_hash))
            try:
                result = subprocess.run(
                    [
                        sys.executable, "-m", "orchestrator", "daemon",
                        "--state-dir", str(root / "state"),
                        "--board-hash", board_hash,
                        "--port", "0",
                        "--project", str(REPO),
                        "--board-root", str(root / "board"),
                        "--token", "x",
                    ],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
            finally:
                windows.close_handle(handle)
            self.assertEqual(result.returncode, 3, result.stderr + result.stdout)
            self.assertEqual(
                state.read_status(state.StatePaths(root / "state", board_hash)), {}
            )


class DaemonPortTests(unittest.TestCase):
    @unittest.skipUnless(windows.IS_WINDOWS, "named mutexes require Windows")
    def test_port_zero_reports_os_chosen_port(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            token = "port-zero-token"
            daemon = Daemon(
                state_dir=root / "state",
                board_hash="port-zero-test",
                port=0,
                project=REPO,
                board_root=root / "board",
                token=token,
                control_poll_s=0.05,
            )
            thread = threading.Thread(target=daemon.serve, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 15
                status: dict = {}
                while time.monotonic() < deadline:
                    status = state.read_status(daemon.paths)
                    if status.get("pid") and status.get("port"):
                        break
                    time.sleep(0.05)
                self.assertTrue(status.get("port"), status)
                self.assertNotEqual(status["port"], 0)
                self.assertEqual(status["url"], f"http://127.0.0.1:{status['port']}")
                request = urllib.request.Request(
                    f"http://127.0.0.1:{status['port']}/health",
                    headers={"Authorization": f"Bearer {token}"},
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(json.loads(response.read())["status"], "ok")
            finally:
                daemon.trigger_stop()
                thread.join(10)
                self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
