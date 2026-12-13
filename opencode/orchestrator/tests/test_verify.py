"""Tests for the verification gate (subprocess fixtures in temp packages)."""

from __future__ import annotations

import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from orchestrator import verify


def _write_package(root: Path, scripts: dict[str, str]) -> Path:
    for relative, source in scripts.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")
    return root


GREEN = {
    "scripts/check_contract.py": "print('contract ok')\n",
    "verify.py": "print('package ok')\n",
    "scripts/check_lean.py": "print('lean ok')\n",
}


class GateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_green_gate_runs_every_command(self):
        _write_package(self.root, GREEN)
        result = verify.run_gate(self.root)
        self.assertTrue(result["green"])
        self.assertIsNone(result["failed"])
        self.assertEqual([c["name"] for c in result["commands"]], ["contract", "verify", "lean"])
        for command in result["commands"]:
            self.assertEqual(command["exit_code"], 0, command)
            self.assertFalse(command["timed_out"])
        self.assertIn("lean ok", result["commands"][2]["tail"])

    def test_red_gate_names_the_failing_command(self):
        scripts = dict(GREEN)
        scripts["scripts/check_lean.py"] = (
            "import sys\nprint('lean error: missing proof')\nsys.exit(2)\n"
        )
        _write_package(self.root, scripts)
        result = verify.run_gate(self.root)
        self.assertFalse(result["green"])
        self.assertEqual(result["failed"], "lean")
        lean = result["commands"][2]
        self.assertEqual(lean["exit_code"], 2)
        self.assertIn("lean error: missing proof", lean["tail"])
        self.assertEqual(result["commands"][0]["exit_code"], 0)

    def test_tail_keeps_only_the_last_lines(self):
        _write_package(
            self.root,
            {"verify.py": "for i in range(50):\n    print(f'line {i}')\n"},
        )
        command = verify.run_command(
            self.root, "verify", (sys.executable, "verify.py"), tail_lines=5
        )
        self.assertEqual(command["exit_code"], 0)
        self.assertEqual(command["tail"].splitlines(), [f"line {i}" for i in range(45, 50)])

    def test_missing_script_is_a_failed_command_not_an_exception(self):
        _write_package(self.root, {"verify.py": "print('ok')\n"})
        result = verify.run_gate(
            self.root,
            [("contract", (sys.executable, "scripts/check_contract.py"))],
        )
        self.assertFalse(result["green"])
        self.assertEqual(result["failed"], "contract")
        command = result["commands"][0]
        self.assertNotEqual(command["exit_code"], 0)
        self.assertIn("check_contract.py", command["tail"])

    def test_timeout_kills_the_child(self):
        _write_package(
            self.root,
            {"verify.py": "import time\nprint('start', flush=True)\ntime.sleep(30)\n"},
        )
        started = time.monotonic()
        command = verify.run_command(
            self.root, "verify", (sys.executable, "verify.py"), timeout=0.5
        )
        elapsed = time.monotonic() - started
        self.assertTrue(command["timed_out"])
        self.assertIsNotNone(command["exit_code"])
        self.assertNotEqual(command["exit_code"], 0)
        self.assertLess(elapsed, 15.0)
        self.assertIn("start", command["tail"])


class DoneRuleTests(unittest.TestCase):
    GREEN_GATE = {"green": True, "failed": None, "commands": []}

    def test_done_needs_green_gate_approved_and_distinct(self):
        self.assertTrue(
            verify.done_allowed(self.GREEN_GATE, "APPROVED", "ses-worker", "ses-reviewer")
        )

    def test_same_session_cannot_approve_done(self):
        self.assertFalse(
            verify.done_allowed(self.GREEN_GATE, "APPROVED", "ses-worker", "ses-worker")
        )

    def test_missing_reviewer_cannot_approve_done(self):
        self.assertFalse(verify.done_allowed(self.GREEN_GATE, "APPROVED", "ses-worker", None))

    def test_not_approved_is_not_done(self):
        self.assertFalse(
            verify.done_allowed(self.GREEN_GATE, "CHANGES", "ses-worker", "ses-reviewer")
        )
        self.assertFalse(
            verify.done_allowed(self.GREEN_GATE, None, "ses-worker", "ses-reviewer")
        )

    def test_red_gate_is_never_done(self):
        red = {"green": False, "failed": "lean", "commands": []}
        self.assertFalse(verify.done_allowed(red, "APPROVED", "ses-worker", "ses-reviewer"))
        self.assertFalse(verify.done_allowed(None, "APPROVED", "ses-worker", "ses-reviewer"))


if __name__ == "__main__":
    unittest.main()
