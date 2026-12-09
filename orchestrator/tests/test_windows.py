"""Tests for the Windows process-control helpers."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from orchestrator import windows


@unittest.skipUnless(windows.IS_WINDOWS, "Windows-only process control")
class MutexTests(unittest.TestCase):
    def test_mutex_single_instance(self):
        name = f"Local\\orchestrator-test-{os.getpid()}-{time.time_ns()}"
        handle, existed = windows.create_mutex(name)
        self.assertFalse(existed)
        try:
            self.assertTrue(windows.is_mutex_running(name))
            second, existed_again = windows.create_mutex(name)
            self.assertTrue(existed_again)
            windows.close_handle(second)
            with self.assertRaises(windows.AlreadyRunning):
                windows.acquire_singleton(name)
        finally:
            windows.close_handle(handle)
        self.assertFalse(windows.is_mutex_running(name))

    def test_create_mutex_ignores_stale_last_error(self):
        ctypes.set_last_error(windows.ERROR_ALREADY_EXISTS)
        # CreateMutexW does not promise to reset last error on a fresh object
        with mock.patch.object(windows._kernel32, "CreateMutexW", return_value=1):
            handle, existed = windows.create_mutex("Local\\mocked")
        self.assertEqual(handle, 1)
        self.assertFalse(existed)

    def test_detach_creation_flags(self):
        flags = windows.detach_creation_flags()
        self.assertTrue(flags & windows.DETACHED_PROCESS)
        self.assertTrue(flags & windows.CREATE_NEW_PROCESS_GROUP)


@unittest.skipUnless(windows.IS_WINDOWS, "Windows-only process control")
class ProcessIdentityTests(unittest.TestCase):
    def test_identity_of_self_is_stable(self):
        first = windows.process_identity(os.getpid())
        second = windows.process_identity(os.getpid())
        self.assertIsNotNone(first)
        self.assertEqual(first[0], os.getpid())
        self.assertEqual(first, second)
        self.assertTrue(windows.is_pid_alive(os.getpid()))

    def test_identity_of_exited_child_is_gone(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        pid = child.pid
        child.wait(timeout=30)
        self.assertFalse(windows.is_pid_alive(pid))


@unittest.skipUnless(windows.IS_WINDOWS, "Windows-only process control")
class JobAndTerminationTests(unittest.TestCase):
    def test_job_object_kills_assigned_tree(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        job = None
        try:
            job = windows.create_job()
            try:
                windows.assign_process(job, child.pid)
            except OSError as exc:
                self.skipTest(f"cannot assign process to a job here: {exc}")
            windows.terminate_job(job)
            child.wait(timeout=10)
            self.assertIsNotNone(child.returncode)
        finally:
            if job is not None:
                windows.close_handle(job)
            if child.poll() is None:
                child.kill()

    def test_terminate_tree_with_grace(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        started = time.monotonic()
        gone = windows.terminate_tree_with_grace(child.pid, grace_s=0.2)
        elapsed = time.monotonic() - started
        self.assertTrue(gone)
        self.assertGreaterEqual(elapsed, 0.2)
        child.wait(timeout=10)

    def test_terminate_tree_returns_fast_for_dead_pid(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait(timeout=30)
        started = time.monotonic()
        self.assertTrue(windows.terminate_tree_with_grace(child.pid, grace_s=5))
        self.assertLess(time.monotonic() - started, 4)


if __name__ == "__main__":
    unittest.main()
