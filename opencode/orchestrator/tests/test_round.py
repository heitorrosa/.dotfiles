"""Tests for the round state machine against stub board/session ports."""

from __future__ import annotations

import unittest

from orchestrator.round import (
    DispatchRefused,
    Round,
    RoundBlocked,
    RoundError,
    wake_fingerprint,
)


class StubBoard:
    def __init__(self, messages=None):
        self.messages = list(messages or [])
        self.posts: list[tuple] = []
        self.verdicts: list[tuple] = []

    def post(self, to, type, body, task_id=None):
        self.posts.append((to, type, body, task_id))

    def read(self, since=None):
        return self.messages

    def verdict(self, task_id, verdict, evidence):
        self.verdicts.append((task_id, verdict, evidence))


class StubSessions:
    def __init__(self, waits=None):
        self.waits = list(waits or [])
        self.created: list[tuple] = []
        self.prompts: list[tuple] = []
        self.interrupts: list[str] = []
        self.logs: list[tuple] = []

    def create(self, directory, title):
        session_id = f"ses-{len(self.created) + 1}"
        self.created.append((directory, title))
        return session_id

    def prompt(self, session_id, text):
        self.prompts.append((session_id, text))

    def wait(self, session_id, timeout):
        item = self.waits.pop(0) if self.waits else {"status": "idle"}
        if isinstance(item, BaseException):
            raise item
        return item

    def interrupt(self, session_id):
        self.interrupts.append(session_id)

    def log(self, session_id, after=0):
        self.logs.append((session_id, after))
        return []


def _snapshot(**overrides):
    snapshot = {
        "task": {
            "id": "T-1",
            "title": "prove the bound",
            "status": "running",
            "updated_at": "2026-01-01T00:00:00",
        },
        "overview": [
            {
                "id": "O-0001",
                "revision": 1,
                "body": {"goal": "prove the bound"},
                "created_at": "2026-01-01T00:00:00",
            }
        ],
        "routes": [
            {"id": "R-0001", "body": {"attack": "induction"}, "updated_at": "2026-01-01T00:00:00"}
        ],
        "facts": [{"id": "0123456789abcdef", "status": "verified", "statement": "lemma"}],
        "feedback": [
            {
                "id": "V-0001",
                "body": {"note": "tighten the bound"},
                "report_id": "P-0001",
                "created_at": "2026-01-01T00:00:00",
            }
        ],
        "ignored": {"log_cursor": 7},
    }
    snapshot.update(overrides)
    return snapshot


GREEN_GATE = {"green": True, "failed": None, "commands": []}
RED_GATE = {"green": False, "failed": "lean", "commands": []}


def _round(waits=None, gate=GREEN_GATE, sleeps=None, **kwargs):
    board = StubBoard()
    sessions = StubSessions(waits)
    clock = sleeps if sleeps is not None else []
    round_ = Round(
        "r1",
        board,
        sessions,
        task_id="T-1",
        gate_runner=lambda package: gate,
        sleep=clock.append,
        **kwargs,
    )
    return round_, board, sessions, clock


class FingerprintTests(unittest.TestCase):
    def test_volatile_fields_do_not_change_the_fingerprint(self):
        base = _snapshot()
        noisy = _snapshot()
        noisy["task"]["updated_at"] = "2026-02-02T00:00:00"
        noisy["overview"][0]["created_at"] = "2026-02-02T00:00:00"
        noisy["overview"][0]["log_id"] = "log-99"
        noisy["feedback"][0]["report_id"] = "P-0042"
        noisy["feedback"][0]["ts"] = 12345
        self.assertEqual(wake_fingerprint(base), wake_fingerprint(noisy))

    def test_meaningful_changes_change_the_fingerprint(self):
        base = wake_fingerprint(_snapshot())
        task = _snapshot()
        task["task"]["title"] = "prove a stronger bound"
        facts = _snapshot()
        facts["facts"][0]["status"] = "revoked"
        feedback = _snapshot()
        feedback["feedback"][0]["body"]["note"] = "gap in step 3"
        routes = _snapshot()
        routes["routes"][0]["body"]["attack"] = "contradiction"
        overview = _snapshot()
        overview["overview"][0]["revision"] = 2
        fingerprints = {
            wake_fingerprint(item) for item in (task, facts, feedback, routes, overview)
        }
        self.assertEqual(len(fingerprints), 5)
        self.assertNotIn(base, fingerprints)

    def test_keys_outside_the_five_groups_are_ignored(self):
        base = _snapshot()
        other = _snapshot()
        other["ignored"] = {"log_cursor": 999}
        other["poll_count"] = 12
        self.assertEqual(wake_fingerprint(base), wake_fingerprint(other))


class DispatchTests(unittest.TestCase):
    def test_first_dispatch_wakes_a_worker(self):
        round_, board, sessions, _ = _round()
        session_id = round_.dispatch("C:/work", "worker", "do the round", _snapshot())
        self.assertEqual(session_id, "ses-1")
        self.assertEqual(sessions.created, [("C:/work", "worker")])
        self.assertEqual(sessions.prompts, [("ses-1", "do the round")])
        self.assertEqual(len(board.posts), 1)
        self.assertEqual(board.posts[0][0], "ALL")
        self.assertIsNotNone(round_.state["fingerprint"])

    def test_unchanged_fingerprint_refuses_dispatch(self):
        round_, _, sessions, _ = _round()
        round_.dispatch("C:/work", "worker", "first", _snapshot())
        with self.assertRaises(DispatchRefused):
            round_.dispatch("C:/work", "worker", "again", _snapshot())
        self.assertEqual(len(sessions.created), 1)
        self.assertEqual(len(sessions.prompts), 1)

    def test_changed_fingerprint_wakes_again(self):
        round_, _, sessions, _ = _round()
        round_.dispatch("C:/work", "worker", "first", _snapshot())
        changed = _snapshot()
        changed["facts"][0]["status"] = "revoked"
        session_id = round_.dispatch("C:/work", "worker", "second", changed)
        self.assertEqual(session_id, "ses-2")
        self.assertEqual(len(sessions.created), 2)


class WaitTests(unittest.TestCase):
    def test_transient_failure_retries_then_succeeds(self):
        sleeps: list[float] = []
        round_, _, sessions, _ = _round(
            waits=[RuntimeError("boom"), {"status": "idle"}], sleeps=sleeps
        )
        round_.dispatch("C:/work", "worker", "go", _snapshot())
        result = round_.wait()
        self.assertEqual(result, {"status": "idle"})
        self.assertEqual(round_.state["failures"], 0)
        self.assertEqual(round_.state["status"], "running")
        self.assertEqual(sleeps, [round_.poll_interval])

    def test_failures_reaching_the_cap_block_the_round(self):
        sleeps: list[float] = []
        round_, _, _, _ = _round(
            waits=[RuntimeError("boom")] * 5, sleeps=sleeps, max_failures=5
        )
        round_.dispatch("C:/work", "worker", "go", _snapshot())
        with self.assertRaises(RoundBlocked):
            round_.wait()
        state = round_.state
        self.assertEqual(state["status"], "blocked")
        self.assertEqual(state["failures"], 5)
        self.assertEqual(state["failed_command"], "session.wait(ses-1)")
        self.assertIn("boom", state["last_error"])
        self.assertEqual(len(sleeps), 4)

    def test_timeout_resets_the_failure_counter(self):
        sleeps: list[float] = []
        round_, _, _, _ = _round(
            waits=[
                RuntimeError("a"),
                RuntimeError("b"),
                TimeoutError("still busy"),
                RuntimeError("c"),
                RuntimeError("d"),
                {"status": "idle"},
            ],
            sleeps=sleeps,
            max_failures=5,
        )
        round_.dispatch("C:/work", "worker", "go", _snapshot())
        round_.wait()
        # without the timeout reset, the fifth failure would have blocked
        self.assertEqual(round_.state["failures"], 0)
        self.assertEqual(round_.state["status"], "running")
        self.assertEqual(len(sleeps), 5)

    def test_wait_without_a_session_is_an_error(self):
        round_, _, _, _ = _round()
        with self.assertRaises(RoundError):
            round_.wait()


class RoundFlowTests(unittest.TestCase):
    def _approved_round(self, gate=GREEN_GATE, reviewer="ses-reviewer"):
        round_, board, sessions, _ = _round(gate=gate)
        round_.dispatch("C:/work", "worker", "go", _snapshot())
        round_.wait()
        round_.review(reviewer, "APPROVED", "checked the proof")
        round_.gate("C:/package")
        return round_, board

    def test_happy_path_done_then_land_then_retro(self):
        round_, board = self._approved_round()
        result = round_.verdict()
        self.assertEqual(result["verdict"], "done")
        self.assertTrue(result["gate_green"])
        self.assertTrue(result["approved"])
        self.assertTrue(result["distinct_reviewer"])
        self.assertEqual(board.verdicts[0][0], "T-1")
        self.assertEqual(board.verdicts[0][1], "done")
        round_.land()
        self.assertEqual(round_.state["status"], "landed")
        summary = round_.retro("clean round")
        self.assertEqual(summary["verdict"], "done")
        self.assertEqual(round_.state["phase"], "retro")
        self.assertEqual(round_.state["status"], "complete")

    def test_red_gate_forces_rework(self):
        round_, _ = self._approved_round(gate=RED_GATE)
        result = round_.verdict()
        self.assertEqual(result["verdict"], "rework")
        self.assertIn("gate failed: lean", result["reasons"])
        with self.assertRaises(RoundBlocked):
            round_.land()

    def test_approved_from_the_worker_session_is_refused(self):
        round_, _ = self._approved_round(reviewer="ses-1")
        result = round_.verdict()
        self.assertEqual(result["verdict"], "rework")
        self.assertFalse(result["distinct_reviewer"])
        self.assertIn(
            "reviewer session is not distinct from the worker session", result["reasons"]
        )

    def test_non_approved_review_forces_rework(self):
        round_, _ = self._approved_round()
        round_.review("ses-reviewer", "CHANGES", "step 3 is wrong")
        result = round_.verdict()
        self.assertEqual(result["verdict"], "rework")
        self.assertTrue(result["gate_green"])
        self.assertFalse(result["approved"])


if __name__ == "__main__":
    unittest.main()
