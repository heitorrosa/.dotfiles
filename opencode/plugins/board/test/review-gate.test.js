import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { createReviewGate } from "../src/gates/review-gate.js";
import { REVIEW_NOTE_RE } from "../src/gates/review-policy.js";

const SID = "ses_review_gate_test";

function gate() {
  return createReviewGate({ log: () => {} });
}

test("REVIEW READY records, blocks subagent, allows read and verdict, clears", () => {
  const g = gate();
  g.note(SID, "[board] REVIEW READY t-abc");
  assert.deepEqual(g.pending(SID), ["t-abc"]);

  const blocked = g.beforeTool({ sessionID: SID, tool: "subagent", input: { prompt: "x" } });
  assert.equal(blocked.block, true);
  assert.match(blocked.content, /^\[board\] REVIEW REQUIRED: t-abc\. /);

  assert.equal(g.beforeTool({ sessionID: SID, tool: "read", input: { filePath: "a.js" } }), undefined);
  assert.equal(
    g.beforeTool({ sessionID: SID, tool: "board_verdict", input: { task_id: "t-abc", verdict: "pass" } }),
    undefined,
  );

  g.afterTool({ sessionID: SID, tool: "board_verdict", status: "completed", input: { task_id: "t-abc" } });
  assert.deepEqual(g.pending(SID), []);
  assert.equal(g.beforeTool({ sessionID: SID, tool: "subagent", input: {} }), undefined);
});

test("REVIEWER DONE variant records", () => {
  const g = gate();
  g.note(SID, "text [board] REVIEWER DONE t-done more text");
  assert.deepEqual(g.pending(SID), ["t-done"]);
  assert.equal(g.beforeTool({ sessionID: SID, tool: "bash", input: {} }).block, true);
});

test("resolution tools allowed while pending, even with empty input", () => {
  const g = gate();
  g.note(SID, "[board] REVIEW READY t-abc");
  for (const tool of [
    "board_verdict",
    "board_task_create",
    "board_task_cancel",
    "board_task_resume",
    "board_post",
  ]) {
    assert.equal(g.beforeTool({ sessionID: SID, tool, input: {} }), undefined, tool);
  }
  assert.equal(g.beforeTool({ sessionID: SID, tool: "subagent", input: {} }).block, true);
  assert.equal(g.beforeTool({ sessionID: SID, tool: "edit", input: {} }).block, true);
  assert.equal(g.beforeTool({ sessionID: SID, tool: "board_reset", input: {} }).block, true);
});

test("no pending = no block", () => {
  const g = gate();
  assert.equal(g.beforeTool({ sessionID: "ses_none", tool: "bash", input: { command: "ls" } }), undefined);
  assert.deepEqual(g.pending("ses_none"), []);
});

test("REVIEW_NOTE_RE is exported by review-policy and matches both wake lines", () => {
  const ready = REVIEW_NOTE_RE.exec("[board] REVIEW READY t-abc");
  assert.equal(ready && ready[1], "t-abc");
  const done = REVIEW_NOTE_RE.exec("text [board] REVIEWER DONE t-done more");
  assert.equal(done && done[1], "t-done");
  assert.equal(REVIEW_NOTE_RE.exec("no review line here"), null);
});

test("self-attach tools are allowed while a review is pending", () => {
  const g = gate();
  g.note(SID, "[board] REVIEW READY t-abc");
  for (const tool of ["board_task_attach", "board_attach"]) {
    assert.equal(g.beforeTool({ sessionID: SID, tool, input: {} }), undefined, tool);
  }
  assert.equal(g.beforeTool({ sessionID: SID, tool: "edit", input: {} }).block, true);
});

test("terminal task status bypasses the review gate and drops the stale id", () => {
  for (const status of ["done", "cancelled", "failed"]) {
    const g = gate();
    g.note(SID, "[board] REVIEW READY t-done");
    assert.equal(g.beforeTool({ sessionID: SID, tool: "edit", input: {} }, { id: "t-done", status }), undefined);
    assert.deepEqual(g.pending(SID), []);
  }

  // A terminal task that is not the pending review still blocks.
  const other = gate();
  other.note(SID, "[board] REVIEW READY t-a");
  assert.equal(other.beforeTool({ sessionID: SID, tool: "edit", input: {} }, { id: "t-b", status: "done" }).block, true);
  assert.deepEqual(other.pending(SID), ["t-a"]);

  // Without a task argument the gate keeps its prior blocking behavior.
  const noTask = gate();
  noTask.note(SID, "[board] REVIEW READY t-a");
  assert.equal(noTask.beforeTool({ sessionID: SID, tool: "edit", input: {} }).block, true);
});

test("wake records before the 60s rate limit", () => {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const source = fs.readFileSync(path.join(here, "..", "src", "index.js"), "utf8");
  const wakeStart = source.indexOf("const wake =");
  assert.ok(wakeStart >= 0, "wake function present");
  const span = source.slice(wakeStart, wakeStart + 1500);
  const noteAt = span.indexOf("gate.note(sid");
  const limitAt = span.indexOf("60_000");
  assert.ok(noteAt >= 0, "wake calls gate.note");
  assert.ok(limitAt >= 0, "wake keeps the rate limit");
  assert.ok(noteAt < limitAt, "gate.note must run before the rate-limit return");

  // Repeating the wake for the same session still leaves the id pending.
  const g = gate();
  g.note("ses_r", "[board] REVIEW READY t-3");
  g.note("ses_r", "[board] REVIEW READY t-3");
  assert.deepEqual(g.pending("ses_r"), ["t-3"]);
  assert.equal(g.beforeTool({ sessionID: "ses_r", tool: "edit", input: {} }).block, true);
});

test("wrapped argument shapes are read for verdict, create, post", () => {
  const verdict = gate();
  verdict.note(SID, "[board] REVIEW READY t-wrap");
  assert.equal(verdict.beforeTool({ sessionID: SID, tool: "board_verdict", args: { task_id: "t-wrap" } }), undefined);
  verdict.afterTool({ sessionID: SID, tool: "board_verdict", status: "completed", args: { task_id: "t-wrap" } });
  assert.deepEqual(verdict.pending(SID), []);

  const create = gate();
  create.note(SID, "[board] REVIEW READY t-wrap");
  assert.equal(
    create.beforeTool({ sessionID: SID, tool: "board_task_create", input: { args: { parent_task_id: "t-wrap" } } }),
    undefined,
  );
  create.afterTool({
    sessionID: SID,
    tool: "board_task_create",
    status: "completed",
    input: { args: { parent_task_id: "t-wrap" } },
  });
  assert.deepEqual(create.pending(SID), []);

  const other = gate();
  other.note(SID, "[board] REVIEW READY t-wrap");
  assert.equal(
    other.beforeTool({ sessionID: SID, tool: "board_task_create", arguments: { parent_task_id: "t-other" } }),
    undefined,
  );
  assert.equal(
    other.beforeTool({ sessionID: SID, tool: "board_task_create", arguments: { parent_task_id: "t-wrap" } }),
    undefined,
  );

  const post = gate();
  post.note(SID, "[board] REVIEW READY t-wrap");
  assert.equal(post.beforeTool({ sessionID: SID, tool: "board_post", args: { type: "ASK" } }), undefined);
  assert.equal(post.beforeTool({ sessionID: SID, tool: "board_post", args: { type: "INFO" } }), undefined);

  const direct = gate();
  direct.note(SID, "[board] REVIEW READY t-direct");
  assert.equal(direct.beforeTool({ sessionID: SID, tool: "board_verdict", input: { task_id: "t-direct" } }), undefined);
});
