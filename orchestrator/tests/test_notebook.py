"""Tests for the per-problem research notebook: records, facts, locking, export."""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from orchestrator import notebook


class NotebookTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.board = Path(self._tmp.name) / "board"
        self.nb = notebook.Notebook("demo", self.board, lock_poll=0.002)


class FactContentIdTests(unittest.TestCase):
    def test_stable_under_predecessor_order_and_glossary_order(self):
        first = notebook.fact_content_id(
            "problem", "statement", "proof", ["p2", "p1"], {"beta": "b", "alpha": "a"}
        )
        second = notebook.fact_content_id(
            "problem", "statement", "proof", ["p1", "p2"], {"alpha": "a", "beta": "b"}
        )
        self.assertEqual(first, second)

    def test_stable_under_whitespace_and_line_endings(self):
        first = notebook.fact_content_id(
            "problem", "all  primes\r\nare odd", "by\ttruth\n", [], {}
        )
        second = notebook.fact_content_id(
            "problem", " all primes are odd ", "by truth", [], {}
        )
        self.assertEqual(first, second)

    def test_changes_with_meaningful_content(self):
        base = notebook.fact_content_id("problem", "statement", "proof")
        self.assertNotEqual(base, notebook.fact_content_id("other", "statement", "proof"))
        self.assertNotEqual(base, notebook.fact_content_id("problem", "statement 2", "proof"))
        self.assertNotEqual(base, notebook.fact_content_id("problem", "statement", "proof 2"))
        self.assertNotEqual(
            base, notebook.fact_content_id("problem", "statement", "proof", ["p1"])
        )

    def test_duplicate_predecessors_do_not_matter(self):
        dup = notebook.fact_content_id("p", "s", "pr", ["a", "a", "b"])
        clean = notebook.fact_content_id("p", "s", "pr", ["a", "b"])
        self.assertEqual(dup, clean)

    def test_is_sixteen_hex(self):
        fact_id = notebook.fact_content_id("p", "s", "pr")
        self.assertRegex(fact_id, r"^[0-9a-f]{16}$")


class RecordTests(NotebookTestCase):
    def test_save_read_and_list(self):
        first = self.nb.save_record("overview", {"title": "hello"})
        second = self.nb.save_record("conjecture", {"claim": "x"})
        self.assertEqual(first["id"], "O-0001")
        self.assertEqual(second["id"], "C-0001")
        self.assertEqual(first["revision"], 1)
        self.assertEqual(first["body"], {"title": "hello"})
        self.assertEqual(self.nb.get_record(first["id"])["body"], {"title": "hello"})
        self.assertEqual([r["id"] for r in self.nb.list_records()], ["C-0001", "O-0001"])
        self.assertEqual([r["id"] for r in self.nb.list_records("conjecture")], ["C-0001"])
        self.assertIsNone(self.nb.get_record("O-0404"))

    def test_display_ids_increment_per_type(self):
        ids = []
        for record_type in ("route", "route", "lead", "route", "lead"):
            ids.append(self.nb.save_record(record_type, {}))
        self.assertEqual(
            [record["id"] for record in ids], ["R-0001", "R-0002", "L-0001", "R-0003", "L-0002"]
        )
        self.assertEqual(len({record["id"] for record in ids}), 5)

    def test_update_needs_current_revision(self):
        record = self.nb.save_record("route", {"step": 1})
        with self.assertRaises(notebook.RevisionConflict) as caught:
            self.nb.save_record("route", {"step": 2}, record_id=record["id"], expected_revision=0)
        self.assertEqual(caught.exception.actual, 1)
        updated = self.nb.save_record(
            "route", {"step": 2}, record_id=record["id"], expected_revision=1
        )
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["body"], {"step": 2})
        self.assertEqual(len(updated["history"]), 2)
        with self.assertRaises(notebook.RevisionConflict):
            self.nb.save_record("route", {"step": 3}, record_id=record["id"], expected_revision=1)

    def test_update_without_expected_revision_is_rejected(self):
        record = self.nb.save_record("feedback", {"note": "n"})
        with self.assertRaises(ValueError):
            self.nb.save_record("feedback", {"note": "m"}, record_id=record["id"])

    def test_request_id_replay_returns_first_result_and_writes_nothing(self):
        first = self.nb.save_record("experience", {"n": 1}, request_id="req-1")
        replay = self.nb.save_record("experience", {"n": 2}, request_id="req-1")
        self.assertEqual(replay, first)
        self.assertEqual(len(self.nb.list_records()), 1)
        self.assertEqual(self.nb.get_record(first["id"])["body"], {"n": 1})

    def test_replay_wins_over_a_stale_expected_revision(self):
        first = self.nb.save_record("lead", {"n": 1}, request_id="req-1")
        self.nb.save_record(
            "lead", {"n": 2}, record_id=first["id"], expected_revision=1, request_id="req-2"
        )
        replay = self.nb.save_record(
            "lead", {"n": 3}, record_id=first["id"], expected_revision=1, request_id="req-1"
        )
        self.assertEqual(replay["revision"], 1)
        self.assertEqual(self.nb.get_record(first["id"])["revision"], 2)

    def test_unknown_type_and_bad_body_are_rejected(self):
        with self.assertRaises(ValueError):
            self.nb.save_record("bogus", {})
        with self.assertRaises(ValueError):
            self.nb.save_record("overview", ["not", "a", "mapping"])

    def test_persists_across_instances(self):
        record = self.nb.save_record("report", {"summary": "done"})
        again = notebook.Notebook("demo", self.board)
        self.assertEqual(again.get_record(record["id"])["body"], {"summary": "done"})


class FactTests(NotebookTestCase):
    def test_publish_stores_proof_file_and_verifies(self):
        fact = self.nb.publish_fact("A", "proof a")
        self.assertRegex(fact["id"], r"^[0-9a-f]{16}$")
        self.assertEqual(fact["status"], "verified")
        self.assertEqual(fact["proof_path"], f"knowledge/proofs/{fact['id']}.md")
        self.assertEqual(self.nb.proof_path(fact["id"]).read_text(encoding="utf-8"), "proof a")
        report = self.nb.verify_fact(fact["id"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["closure"], [fact["id"]])

    def test_chain_closure_includes_every_predecessor(self):
        a = self.nb.publish_fact("A", "pa")
        b = self.nb.publish_fact("B", "pb", predecessors=[a["id"]])
        c = self.nb.publish_fact("C", "pc", predecessors=[b["id"]])
        report = self.nb.verify_fact(c["id"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["closure"], sorted([a["id"], b["id"], c["id"]]))

    def test_duplicate_predecessors_collapse(self):
        a = self.nb.publish_fact("A", "pa")
        first = self.nb.publish_fact("B", "pb", predecessors=[a["id"], a["id"]])
        second = self.nb.publish_fact("B", "pb", predecessors=[a["id"]])
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["predecessors"], [a["id"]])

    def test_identical_content_is_idempotent(self):
        first = self.nb.publish_fact("A  statement", "proof\nline")
        second = self.nb.publish_fact(" A statement ", "proof line")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.nb.list_facts()), 1)

    def test_publish_rejects_missing_predecessor(self):
        with self.assertRaises(notebook.VerificationFailed):
            self.nb.publish_fact("B", "pb", predecessors=["0123456789abcdef"])

    def test_publish_rejects_revoked_predecessor(self):
        a = self.nb.publish_fact("A", "pa")
        self.nb.revoke_fact(a["id"])
        with self.assertRaises(notebook.VerificationFailed):
            self.nb.publish_fact("B", "pb", predecessors=[a["id"]])

    def test_publish_rejects_empty_statement(self):
        with self.assertRaises(notebook.NotebookError):
            self.nb.publish_fact("   ", "proof")

    def test_fact_request_replay(self):
        first = self.nb.publish_fact("A", "pa", request_id="fact-1")
        replay = self.nb.publish_fact("A", "pa", request_id="fact-1")
        self.assertEqual(replay, first)

    def test_revoked_fact_is_not_republished(self):
        fact = self.nb.publish_fact("A", "pa")
        self.nb.revoke_fact(fact["id"])
        with self.assertRaises(notebook.NotebookError):
            self.nb.publish_fact("A", "pa")

    def test_bad_fact_id_is_rejected(self):
        for bad in ("", "xyz", "../../etc/passwd", "0123456789abcde"):
            with self.assertRaises(ValueError):
                self.nb.get_fact(bad)


class RevocationTests(NotebookTestCase):
    def setUp(self):
        super().setUp()
        self.a = self.nb.publish_fact("A", "pa")
        self.b = self.nb.publish_fact("B", "pb", predecessors=[self.a["id"]])
        self.c = self.nb.publish_fact("C", "pc", predecessors=[self.b["id"]])
        self.other = self.nb.publish_fact("X", "px")

    def test_revoke_cascades_to_descendants_only(self):
        result = self.nb.revoke_fact(self.a["id"], reason="counterexample")
        self.assertEqual(result["revoked"], sorted([self.a["id"], self.b["id"], self.c["id"]]))
        for fact_id in (self.a["id"], self.b["id"], self.c["id"]):
            self.assertEqual(self.nb.get_fact(fact_id)["status"], "revoked")
        self.assertEqual(self.nb.get_fact(self.other["id"])["status"], "verified")
        report = self.nb.verify_fact(self.a["id"])
        self.assertFalse(report["ok"])
        self.assertTrue(any("revoked" in error for error in report["errors"]))

    def test_revoke_reopens_referencing_conjectures(self):
        conjecture = self.nb.save_record(
            "conjecture", {"status": "proven", "fact_id": self.c["id"]}
        )
        unaffected = self.nb.save_record(
            "conjecture", {"status": "proven", "fact_id": self.other["id"]}
        )
        result = self.nb.revoke_fact(self.a["id"])
        self.assertEqual(result["reopened"], [conjecture["id"]])
        reopened = self.nb.get_record(conjecture["id"])
        self.assertEqual(reopened["body"]["status"], "open")
        self.assertEqual(reopened["body"]["reopened_by"], self.a["id"])
        self.assertEqual(reopened["revision"], 2)
        self.assertEqual(
            self.nb.get_record(unaffected["id"])["body"]["status"], "proven"
        )

    def test_revoke_is_idempotent(self):
        first = self.nb.revoke_fact(self.a["id"], request_id="rev-1")
        replay = self.nb.revoke_fact(self.a["id"], request_id="rev-1")
        self.assertEqual(replay, first)
        again = self.nb.revoke_fact(self.a["id"])
        self.assertEqual(again["revoked"], [])


class SupersedeTests(NotebookTestCase):
    def test_supersede_keeps_old_fact_verified(self):
        old = self.nb.publish_fact("A", "old proof")
        new = self.nb.supersede_fact(old["id"], "new proof")
        self.assertNotEqual(old["id"], new["id"])
        self.assertEqual(self.nb.get_fact(old["id"])["status"], "verified")
        self.assertEqual(self.nb.get_fact(old["id"])["superseded_by"], new["id"])
        self.assertIn(old["id"], new["predecessors"])
        self.assertEqual(new["statement"], "A")
        self.assertTrue(self.nb.verify_fact(new["id"])["ok"])

    def test_supersede_replay(self):
        old = self.nb.publish_fact("A", "old proof")
        new = self.nb.supersede_fact(old["id"], "new proof", request_id="sup-1")
        replay = self.nb.supersede_fact(old["id"], "new proof", request_id="sup-1")
        self.assertEqual(replay, new)

    def test_revoking_the_original_revokes_the_replacement(self):
        old = self.nb.publish_fact("A", "old proof")
        new = self.nb.supersede_fact(old["id"], "new proof")
        result = self.nb.revoke_fact(old["id"])
        self.assertEqual(result["revoked"], sorted([old["id"], new["id"]]))


class LockTests(NotebookTestCase):
    def test_stale_lock_is_taken_over(self):
        self.nb.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.nb.lock_path.write_text(
            json.dumps(
                {
                    "pid": 999999,
                    "host": socket.gethostname(),
                    "created": time.time() - 3600,
                    "token": "stale",
                }
            ),
            encoding="utf-8",
        )
        record = self.nb.save_record("overview", {"ok": True})
        self.assertTrue(record["id"].startswith("O-"))
        self.assertFalse(self.nb.lock_path.exists())

    def test_live_lock_times_out(self):
        busy = notebook.Notebook("busy", self.board, lock_timeout=0.2, lock_poll=0.01)
        busy.lock_path.parent.mkdir(parents=True, exist_ok=True)
        busy.lock_path.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "host": socket.gethostname(),
                    "created": time.time(),
                    "token": "held",
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(TimeoutError):
            busy.save_record("overview", {})
        self.assertTrue(busy.lock_path.exists())

    def test_garbage_lock_older_than_grace_is_taken_over(self):
        self.nb.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.nb.lock_path.write_text("not json", encoding="utf-8")
        old = time.time() - 3600
        os.utime(self.nb.lock_path, (old, old))
        record = self.nb.save_record("lead", {})
        self.assertEqual(record["revision"], 1)


class ConcurrencyTests(NotebookTestCase):
    def test_concurrent_updates_serialize_on_revision(self):
        record = self.nb.save_record("experience", {"writes": 0})
        threads_count, per_thread = 6, 8
        errors: list[BaseException] = []

        def worker():
            try:
                for _ in range(per_thread):
                    while True:
                        current = self.nb.get_record(record["id"])
                        try:
                            self.nb.save_record(
                                "experience",
                                {"writes": current["body"]["writes"] + 1},
                                record_id=record["id"],
                                expected_revision=current["revision"],
                            )
                            break
                        except notebook.RevisionConflict:
                            continue
            except BaseException as exc:  # noqa: BLE001 - collected for the assertion
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(threads_count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120)
        self.assertEqual(errors, [])
        final = self.nb.get_record(record["id"])
        self.assertEqual(final["revision"], 1 + threads_count * per_thread)
        self.assertEqual(final["body"]["writes"], threads_count * per_thread)

    def test_concurrent_creates_and_reads_never_tear(self):
        threads_count, per_thread = 6, 5
        errors: list[BaseException] = []
        stop = threading.Event()

        def creator(index: int):
            try:
                for n in range(per_thread):
                    self.nb.save_record("lead", {"thread": index, "n": n})
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def reader():
            try:
                while not stop.is_set():
                    for path in self.nb.records_dir.glob("*.json") if self.nb.records_dir.is_dir() else []:
                        json.loads(path.read_text(encoding="utf-8"))
            except BaseException as exc:  # noqa: BLE001 - a torn read is a failure
                errors.append(exc)

        read_thread = threading.Thread(target=reader)
        read_thread.start()
        threads = [threading.Thread(target=creator, args=(i,)) for i in range(threads_count)]
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(120)
        finally:
            stop.set()
            read_thread.join(30)
        self.assertEqual(errors, [])
        records = self.nb.list_records()
        self.assertEqual(len(records), threads_count * per_thread)
        self.assertEqual(len({record["id"] for record in records}), len(records))
        self.assertEqual([path.name for path in self.nb.root.glob("*.tmp")], [])


class ExportTests(NotebookTestCase):
    def test_export_renders_notebook_and_copies_proofs(self):
        fact = self.nb.publish_fact("A is prime", "checked by hand")
        self.nb.save_record("conjecture", {"status": "open", "fact_id": fact["id"]})
        target = Path(self._tmp.name) / "math-repo"
        result = self.nb.export(target)
        results_dir = target / "results" / "demo"
        markdown = (results_dir / "NOTEBOOK.md").read_text(encoding="utf-8")
        self.assertIn("C-0001", markdown)
        self.assertIn(fact["id"], markdown)
        self.assertIn("A is prime", markdown)
        self.assertIn("checked by hand", markdown)
        copied = results_dir / "knowledge" / "proofs" / f"{fact['id']}.md"
        self.assertEqual(copied.read_text(encoding="utf-8"), "checked by hand")
        self.assertEqual(result["proofs_copied"], 1)
        self.assertTrue(Path(result["notebook"]).exists())

    def test_export_writes_nothing_until_called(self):
        self.nb.publish_fact("A", "proof")
        self.assertFalse((Path(self._tmp.name) / "math-repo").exists())

    def test_export_target_inside_store_is_rejected(self):
        with self.assertRaises(ValueError):
            self.nb.export(self.nb.root)


class SlugAndPathTests(NotebookTestCase):
    def test_slug_rejects_traversal(self):
        for bad in ("../evil", "a/b", "a\\b", "", "..", "a..b"):
            with self.assertRaises(ValueError):
                notebook.Notebook(bad, self.board)

    def test_records_never_leave_the_notebook_root(self):
        record = self.nb.save_record("overview", {})
        path = self.nb.record_path(record["id"])
        self.assertTrue(str(path).startswith(str(self.nb.root)))
        with self.assertRaises(ValueError):
            self.nb.record_path("../../evil")


if __name__ == "__main__":
    unittest.main()
