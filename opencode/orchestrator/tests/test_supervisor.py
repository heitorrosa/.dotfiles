"""Integration tests for the sidecar lifecycle via the real CLI."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from orchestrator import state, windows
from orchestrator.supervisor import Supervisor

REPO = Path(__file__).resolve().parents[2]


class SupervisorIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.board_root = self.root / "board"
        self.board_root.mkdir()
        self.state_dir = self.root / "state"
        self.sup = Supervisor(
            project_root=REPO,
            board_root=self.board_root,
            state_dir=self.state_dir,
            grace_s=5,
            start_timeout=20,
        )

    def tearDown(self):
        try:
            self.sup.stop()
        except Exception:  # noqa: BLE001 - never mask the test failure
            pass
        self._tmp.cleanup()

    def _cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "orchestrator", *args],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=90,
        )

    def _paths_args(self) -> list[str]:
        return [
            "--state-dir", str(self.state_dir),
            "--board-root", str(self.board_root),
            "--project", str(REPO),
        ]

    def _wait_dead(self, pid: int, timeout: float = 15) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not windows.is_pid_alive(pid):
                return True
            time.sleep(0.05)
        return not windows.is_pid_alive(pid)

    def test_second_start_exits_3_and_daemon_survives_parent(self):
        first = self._cli("start", *self._paths_args(), "--grace", "5")
        self.assertEqual(first.returncode, 0, first.stderr)

        second = self._cli("start", *self._paths_args(), "--grace", "5")
        self.assertEqual(second.returncode, 3, second.stderr + second.stdout)

        # the `start` parent has exited; the detached daemon is still healthy
        status = state.read_status(self.sup.paths)
        self.assertTrue(status.get("pid"))
        self.assertTrue(windows.is_pid_alive(status["pid"]))
        health = self.sup.health(status)
        self.assertIsNotNone(health)
        self.assertEqual(health["pid"], status["pid"])
        self.assertEqual(health["status"], "ok")

        stopped = self._cli("stop", *self._paths_args(), "--grace", "5")
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertTrue(self._wait_dead(status["pid"]))
        self.assertEqual(self.sup.status()["state"], "stopped")

    def test_stale_status_is_reclaimed_then_start_works(self):
        self.sup.paths.ensure()
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_pid = child.pid
        child.wait(timeout=30)
        state.atomic_write_json(
            self.sup.paths.status,
            {"pid": dead_pid, "creation_time": 1, "state": "running", "port": 1, "token": "x"},
        )
        status = self.sup.status()
        self.assertIsNone(status["pid"])
        self.assertEqual(status["state"], "stale")

        started = self.sup.start()
        self.assertEqual(started["state"], "running")
        self.assertTrue(windows.is_pid_alive(started["pid"]))
        self.sup.stop()
        self.assertTrue(self._wait_dead(started["pid"]))

    def test_status_cli_reports_not_running(self):
        result = self._cli("status", *self._paths_args())
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["state"], "stopped")


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.board_root = self.root / "board"
        self.board_root.mkdir()
        self.sup = Supervisor(
            project_root=REPO,
            board_root=self.board_root,
            state_dir=self.root / "state",
            grace_s=0.5,
            start_timeout=20,
        )

    def tearDown(self):
        try:
            self.sup.stop()
        except Exception:  # noqa: BLE001 - never mask the test failure
            pass
        self._tmp.cleanup()

    def test_reconcile_stops_unhealthy_daemon(self):
        self.sup.paths.ensure()
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            ident = windows.process_identity(child.pid)
            self.assertIsNotNone(ident)
            state.atomic_write_json(
                self.sup.paths.status,
                {
                    "pid": child.pid,
                    "creation_time": ident[1],
                    "port": 1,
                    "token": "x",
                    "state": "running",
                },
            )
            status = self.sup.reconcile()
            self.assertEqual(status["state"], "stopped")
            child.wait(timeout=15)
            events = [e["event"] for e in state.read_journal(self.sup.paths)]
            self.assertIn("reconcile_unhealthy", events)
        finally:
            if child.poll() is None:
                child.kill()

    def test_reconcile_keeps_healthy_daemon(self):
        started = self.sup.start()
        status = self.sup.reconcile()
        self.assertEqual(status["state"], "running")
        self.assertEqual(status["pid"], started["pid"])
        self.assertEqual(status["health"]["pid"], started["pid"])


if __name__ == "__main__":
    unittest.main()
