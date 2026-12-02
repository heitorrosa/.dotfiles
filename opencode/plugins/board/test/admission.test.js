import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { createAdmission } from "../src/admission/index.js";

function tmp() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "board-admission-"));
}

const event = (prompt) => ({
  tool: "subagent",
  sessionID: "ses_parent",
  root: "root1",
  input: { prompt },
});

test("admission retries admit once when the lock is busy", async () => {
  let attempts = 0;
  const tasks = {
    async admit() {
      attempts += 1;
      if (attempts === 1) {
        const err = new Error("lock busy");
        err.code = "ELOCKED";
        throw err;
      }
      return { ok: false, reason: "task not ready (running)" };
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  const verdict = await admission.beforeTool(event("[t1;wt-t1]\nx"));
  assert.equal(attempts, 2);
  assert.match(verdict.content, /task not ready/);
});

test("manual admission refuses without a claimed worktree", async () => {
  const dir = tmp();
  const calls = { claim: 0, release: 0 };
  const tasks = {
    async admit() {
      return { ok: true, task: { id: "t1", worktree: null, workspace: "git" } };
    },
    async claim() {
      calls.claim += 1;
    },
    async release() {
      calls.release += 1;
    },
  };
  const admission = createAdmission({
    config: { admission_mode: "manual", canonical_dir: dir, root: "root1" },
    tasks,
  });

  const verdict = await admission.beforeTool(event("[t1;wt-t1]\ndo the thing"));
  assert.ok(verdict && verdict.block);
  assert.match(verdict.content, /manual admission requires board_task_claim/);
  assert.equal(calls.claim, 0);
  assert.equal(calls.release, 1);
});

test("manual admission uses the existing worktree and skips claim", async () => {
  const dir = tmp();
  const brief = path.join(dir, "brief.md");
  fs.writeFileSync(brief, "# brief");
  const calls = { claim: 0 };
  const task = {
    id: "t1",
    workspace: "read",
    brief,
    worktree: { id: "wt-t1", path: dir, mode: "read" },
  };
  const tasks = {
    async admit() {
      return { ok: true, task };
    },
    async claim() {
      calls.claim += 1;
    },
    async release() {},
  };
  const admission = createAdmission({
    config: { admission_mode: "manual", canonical_dir: dir, root: "root1" },
    tasks,
  });

  const input = { prompt: "[t1;wt-t1]\ndo the thing" };
  const verdict = await admission.beforeTool({ ...event(""), input });
  assert.equal(verdict, undefined);
  assert.equal(calls.claim, 0);
  assert.match(input.prompt, /^\[t1;wt-t1\]/);
  assert.match(input.prompt, new RegExp("WORKTREE DIR: " + dir.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&")));
});

test("afterTool treats event.status completed as review even without a session id", async () => {
  const transitions = [];
  const tasks = {
    get: () => ({ id: "t1", status: "dispatching" }),
    async bindSession() {
      throw new Error("should not bind without a session id");
    },
    async transition(root, id, status) {
      transitions.push([root, id, status]);
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  const result = await admission.afterTool({
    tool: "subagent",
    root: "root1",
    status: "completed",
    result: "finished with no parseable identifier",
    input: { prompt: "[t1;wt-t1] x" },
  });
  assert.equal(result, undefined);
  assert.deepEqual(transitions, [["root1", "t1", "review"]]);
});

test("afterTool binds the session before transitioning to review", async () => {
  const order = [];
  const tasks = {
    get: () => ({ id: "t1", status: "running", review_mode: "self" }),
    async bindSession() {
      order.push("bind");
    },
    async transition() {
      order.push("transition");
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  await admission.afterTool({
    tool: "subagent",
    root: "root1",
    status: "completed",
    result: { state: "completed", sessionID: "ses_x" },
    input: { prompt: "[t1;wt-t1] x" },
  });

  assert.deepEqual(order, ["bind", "transition"]);
});

test("afterTool never reopens a done task", async () => {
  const transitions = [];
  const tasks = {
    get: () => ({ id: "t1", status: "done" }),
    async bindSession() {},
    async transition(root, id, status) {
      transitions.push([root, id, status]);
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  const result = await admission.afterTool({
    tool: "subagent",
    root: "root1",
    status: "completed",
    result: { state: "completed", sessionID: "ses_x" },
    input: { prompt: "[t1;wt-t1] x" },
  });

  assert.deepEqual(transitions, []);
  assert.equal(result.status, "running");
});

test("afterTool keeps a background subagent running and binds its session", async () => {
  const transitions = [];
  const bound = [];
  const tasks = {
    get: () => ({ id: "t1", status: "running" }),
    async bindSession(root, id, sessionId) {
      bound.push([root, id, sessionId]);
    },
    async transition(root, id, status) {
      transitions.push([root, id, status]);
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  const result = await admission.afterTool({
    tool: "subagent",
    root: "root1",
    status: "completed",
    result: {
      output: { sessionID: "ses_x", status: "running" },
      metadata: { sessionID: "ses_x", status: "running" },
    },
    input: { prompt: "[t1;wt-t1] x" },
  });

  assert.deepEqual(transitions, []);
  assert.deepEqual(bound, [["root1", "t1", "ses_x"]]);
  assert.equal(result.status, "running");
});

test("afterTool moves a completed foreground subagent to review", async () => {
  const transitions = [];
  const tasks = {
    get: () => ({ id: "t1", status: "running" }),
    async bindSession() {},
    async transition(root, id, status) {
      transitions.push([root, id, status]);
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  await admission.afterTool({
    tool: "subagent",
    root: "root1",
    status: "completed",
    result: { state: "completed", sessionID: "ses_x" },
    input: { prompt: "[t1;wt-t1] x" },
  });

  assert.deepEqual(transitions, [["root1", "t1", "review"]]);
});
