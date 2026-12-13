"""Tests for durable state: atomic status, journal, stale pids, locking."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from orchestrator import state, windows


class StateTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = state.StatePaths(Path(self._tmp.name) / "state", "board123")
        self.paths.ensure()


class AtomicWriteTests(StateTestCase):
    def test_write_and_read(self):
        state.atomic_write_json(self.paths.status, {"a": 1, "b": [1, 2]})
        self.assertEqual(state.read_status(self.paths), {"a": 1, "b": [1, 2]})
        leftovers = list(self.paths.state_dir.glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_read_missing_returns_default(self):
        self.assertEqual(state.read_json(self.paths.status, {"x": 1}), {"x": 1})
        self.assertIsNone(state.read_json(self.paths.status))

    def test_concurrent_writers_never_tear(self):
        writers, per_writer = 8, 25
        errors: list[BaseException] = []
        stop = threading.Event()

        def writer(index: int):
            try:
                for n in range(per_writer):
                    state.atomic_write_json(self.paths.status, {"writer": index, "n": n})
            except BaseException as exc:  # noqa: BLE001 - collected for the assertion
                errors.append(exc)

        def reader():
            while not stop.is_set():
                value = state.read_json(self.paths.status, {})
                if value and ("writer" not in value or "n" not in value):
                    errors.append(AssertionError(f"torn read: {value!r}"))

        read_thread = threading.Thread(target=reader)
        read_thread.start()
        threads = [threading.Thread(target=writer, args=(i,)) for i in range(writers)]
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        finally:
            stop.set()
            read_thread.join(30)
        self.assertEqual(errors, [])
        final = state.read_status(self.paths)
        self.assertIn(final["writer"], range(writers))
        self.assertIn(final["n"], range(per_writer))


class JournalTests(StateTestCase):
    def test_append_and_read(self):
        state.append_journal(self.paths, {"event": "one"})
        state.append_journal(self.paths, {"event": "two", "x": 2})
        entries = state.read_journal(self.paths)
        self.assertEqual([e["event"] for e in entries], ["one", "two"])
        self.assertEqual(entries[1]["x"], 2)
        self.assertTrue(all("ts" in e for e in entries))

    def test_concurrent_appends_are_all_kept(self):
        threads_count, per_thread = 6, 20
        errors: list[BaseException] = []

        def writer(index: int):
            try:
                for n in range(per_thread):
                    state.append_journal(self.paths, {"thread": index, "n": n})
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(threads_count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(errors, [])
        entries = state.read_journal(self.paths)
        self.assertEqual(len(entries), threads_count * per_thread)

    def test_torn_tail_line_is_ignored(self):
        state.append_journal(self.paths, {"event": "ok"})
        with open(self.paths.journal, "a", encoding="utf-8") as fh:
            fh.write('{"event": "torn"')
        self.assertEqual([e["event"] for e in state.read_journal(self.paths)], ["ok"])


class StalePidTests(StateTestCase):
    def test_dead_pid_is_reclaimed(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        pid = child.pid
        child.wait(timeout=30)
        state.atomic_write_json(
            self.paths.status, {"pid": pid, "creation_time": 1, "state": "running", "port": 1234}
        )
        recovered = state.recover_stale(self.paths)
        self.assertIsNone(recovered["pid"])
        self.assertEqual(recovered["state"], "stale")
        self.assertEqual(recovered["stale_pid"], pid)
        self.assertEqual(state.read_status(self.paths)["pid"], None)
        events = [e["event"] for e in state.read_journal(self.paths)]
        self.assertIn("stale_pid_reclaimed", events)

    def test_reused_pid_is_reclaimed_by_creation_time(self):
        identity = windows.process_identity(os.getpid())
        self.assertIsNotNone(identity)
        state.atomic_write_json(
            self.paths.status,
            {"pid": os.getpid(), "creation_time": identity[1] + 1, "state": "running"},
        )
        recovered = state.recover_stale(self.paths)
        self.assertIsNone(recovered["pid"])
        self.assertEqual(recovered["state"], "stale")

    def test_pid_reuse_under_lock_does_not_clobber_newer_status(self):
        pid = os.getpid()
        state.atomic_write_json(
            self.paths.status,
            {"pid": pid, "creation_time": 111, "state": "running", "port": 1},
        )

        def racing_identity(_pid):
            # a new daemon reuses the pid and rewrites the status between the
            # unlocked read and the locked re-check
            state.atomic_write_json(
                self.paths.status,
                {"pid": pid, "creation_time": 222, "state": "running", "port": 2},
            )
            return pid, 333

        recovered = state.recover_stale(self.paths, identity=racing_identity)
        self.assertEqual(recovered["state"], "stale")
        current = state.read_status(self.paths)
        self.assertEqual(current["creation_time"], 222)
        self.assertEqual(current["port"], 2)
        events = [e["event"] for e in state.read_journal(self.paths)]
        self.assertNotIn("stale_pid_reclaimed", events)

    def test_live_matching_pid_is_kept(self):
        identity = windows.process_identity(os.getpid())
        status = {"pid": os.getpid(), "creation_time": identity[1], "state": "running"}
        state.atomic_write_json(self.paths.status, status)
        recovered = state.recover_stale(self.paths)
        self.assertEqual(recovered["pid"], os.getpid())
        self.assertEqual(recovered["state"], "running")


class LockTests(StateTestCase):
    def test_lock_serializes_holders(self):
        order: list[str] = []
        holder_inside = threading.Event()
        release_holder = threading.Event()

        def holder():
            with state.FileLock(self.paths.lock):
                order.append("a-in")
                holder_inside.set()
                release_holder.wait(10)
                order.append("a-out")

        def waiter():
            holder_inside.wait(10)
            with state.FileLock(self.paths.lock, timeout=10):
                order.append("b-in")

        first = threading.Thread(target=holder)
        second = threading.Thread(target=waiter)
        first.start()
        second.start()
        self.assertTrue(holder_inside.wait(10))
        time.sleep(0.2)
        self.assertEqual(order, ["a-in"])
        release_holder.set()
        first.join(10)
        second.join(10)
        self.assertEqual(order, ["a-in", "a-out", "b-in"])

    def test_lock_times_out(self):
        with state.FileLock(self.paths.lock):
            with self.assertRaises(TimeoutError):
                state.FileLock(self.paths.lock, timeout=0.2).acquire()

    def test_update_status_is_read_modify_write(self):
        state.write_status(self.paths, {"counter": 0})
        for _ in range(10):
            state.update_status(self.paths, lambda current: {"counter": current["counter"] + 1})
        self.assertEqual(state.read_status(self.paths)["counter"], 10)


class ControlAndRunTests(StateTestCase):
    def test_control_file_roundtrip(self):
        self.assertIsNone(state.read_control(self.paths))
        state.write_control(self.paths, "stop")
        self.assertEqual(state.read_control(self.paths), "stop")
        state.clear_control(self.paths)
        self.assertIsNone(state.read_control(self.paths))

    def test_new_run_creates_directory(self):
        run_dir = state.new_run(self.paths, "run-1")
        self.assertEqual(run_dir, self.paths.runs / "run-1")
        self.assertTrue(run_dir.is_dir())

    def test_board_hash_is_stable_and_normalized(self):
        first = state.board_hash("C:/some/Board")
        second = state.board_hash("C:/some/Board/")
        self.assertEqual(first, second)
        self.assertEqual(len(first), 12)
        self.assertNotEqual(first, state.board_hash("C:/other"))


if __name__ == "__main__":
    unittest.main()
