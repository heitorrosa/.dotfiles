"""Tests for the BoardPort adapter over boardctl.

A fake boardctl (a Python script run through the configured "node" executable)
covers the success path, a non-zero exit and malformed output, and records the
argv and input files so the adapter's contract is checked exactly.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orchestrator import board

FAKE = """\
import json, os, sys

behavior = os.environ.get("FAKE_BEHAVIOR", "ok")
record_path = os.environ.get("FAKE_RECORD")
args = sys.argv[1:]
record = {"argv": args}
if record_path:
    for i, arg in enumerate(args):
        if arg in ("--body-file", "--evidence") and i + 1 < len(args):
            with open(args[i + 1], encoding="utf-8") as handle:
                record[arg] = handle.read()
    with open(record_path, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
if behavior == "error":
    print(json.dumps({"ok": False, "error": "unknown task 't-1'"}))
    sys.exit(1)
if behavior == "notok":
    print(json.dumps({"ok": False}))
    sys.exit(0)
if behavior == "malformed":
    print("not json")
    sys.exit(0)
if behavior == "empty":
    sys.exit(0)
print(json.dumps({"ok": True, "args": args}))
"""


class BoardCtlTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.fake = self.dir / "fake_boardctl.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.record_path = self.dir / "record.json"
        self.board_dir = self.dir / "board"
        self.board_dir.mkdir()
        self.adapter = board.BoardCtl(
            boardctl=self.fake,
            node=sys.executable,
            board_dir=self.board_dir,
            root="root1",
        )

    def call(self, behavior, method, *args, **kwargs):
        env = {"FAKE_BEHAVIOR": behavior, "FAKE_RECORD": str(self.record_path)}
        with mock.patch.dict(os.environ, env):
            return getattr(self.adapter, method)(*args, **kwargs)

    def record(self):
        return json.loads(self.record_path.read_text(encoding="utf-8"))

    def test_post_success_passes_target_type_and_body_file(self):
        payload = self.call("ok", "post", "ALL", "RESULT", "hello board", task_id="t-1")
        self.assertTrue(payload["ok"])
        record = self.record()
        argv = record["argv"]
        self.assertEqual(argv[0], "post")
        self.assertEqual(argv[argv.index("--to") + 1], "ALL")
        self.assertEqual(argv[argv.index("--type") + 1], "RESULT")
        self.assertEqual(argv[argv.index("--task") + 1], "t-1")
        self.assertEqual(record["--body-file"], "hello board")
        # The adapter always pins the store and root it was configured with.
        self.assertEqual(argv[argv.index("--board-dir") + 1], str(self.board_dir))
        self.assertEqual(argv[argv.index("--root") + 1], "root1")

    def test_post_without_task_omits_the_flag(self):
        self.call("ok", "post", "main", "INFO", "note")
        argv = self.record()["argv"]
        self.assertNotIn("--task", argv)

    def test_read_success_returns_the_payload(self):
        payload = self.call("ok", "read", since="msg-1")
        self.assertTrue(payload["ok"])
        argv = self.record()["argv"]
        self.assertEqual(argv[:4], ["read", "--json", "--since", "msg-1"])

    def test_read_without_since_omits_the_cursor(self):
        self.call("ok", "read")
        argv = self.record()["argv"]
        self.assertEqual(argv[:2], ["read", "--json"])
        self.assertNotIn("--since", argv)

    def test_verdict_success_passes_decision_and_evidence_file(self):
        payload = self.call("ok", "verdict", "t-1", "done", "gate green")
        self.assertTrue(payload["ok"])
        record = self.record()
        argv = record["argv"]
        self.assertEqual(argv[0], "verdict")
        self.assertEqual(argv[argv.index("--task") + 1], "t-1")
        self.assertEqual(argv[argv.index("--decision") + 1], "done")
        self.assertEqual(record["--evidence"], "gate green")

    def test_nonzero_exit_raises_with_the_cli_error(self):
        with self.assertRaises(board.BoardError) as ctx:
            self.call("error", "read")
        self.assertEqual(str(ctx.exception), "unknown task 't-1'")
        self.assertEqual(ctx.exception.returncode, 1)

    def test_malformed_output_raises(self):
        with self.assertRaises(board.BoardError) as ctx:
            self.call("malformed", "read")
        self.assertIn("malformed", str(ctx.exception))

    def test_empty_output_raises(self):
        with self.assertRaises(board.BoardError):
            self.call("empty", "read")

    def test_not_ok_payload_raises(self):
        with self.assertRaises(board.BoardError) as ctx:
            self.call("notok", "read")
        self.assertIn("expected an ok JSON object", str(ctx.exception))

    def test_missing_node_executable_raises(self):
        adapter = board.BoardCtl(boardctl=self.fake, node="no-such-node-binary-xyz")
        with self.assertRaises(board.BoardError) as ctx:
            adapter.read()
        self.assertIn("not found", str(ctx.exception))

    def test_defaults_point_at_the_shipped_cli(self):
        adapter = board.BoardCtl()
        self.assertEqual(adapter.boardctl.name, "boardctl.js")
        self.assertTrue(adapter.boardctl.is_file())
        self.assertEqual(adapter.node, "node")


if __name__ == "__main__":
    unittest.main()
