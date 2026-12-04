import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { createAdmission, getPending, setPending, prunePending } from "../src/admission/index.js";
import {
  loadAdmission,
  AdmissionUnavailableError,
  ADMISSION_UNAVAILABLE,
  ADMISSION_TTL_MS,
} from "../src/admission/index.js";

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

test("session_prompt: a header-bearing body is refused without side effects", async () => {
  let claimed = 0;
  const tasks = {
    async admit() {
      return { ok: false, reason: "task not ready (running)" };
    },
    async claim() {
      claimed += 1;
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });
  const input = { text: "[t1;wt-t1]\ndo the thing" };

  const verdict = await admission.beforeTool({
    tool: "session_prompt",
    sessionID: "ses_parent",
    root: "root1",
    input,
  });

  assert.ok(verdict && verdict.block);
  assert.match(verdict.content, /task not ready/);
  assert.equal(claimed, 0);
  assert.equal(input.text, "[t1;wt-t1]\ndo the thing");
});

test("session_prompt: an admitted body is rewritten in input.text only", async () => {
  const dir = tmp();
  const brief = path.join(dir, "brief.md");
  fs.writeFileSync(brief, "# brief");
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
    async claim() {},
    async release() {},
  };
  const admission = createAdmission({
    config: { admission_mode: "manual", canonical_dir: dir, root: "root1" },
    tasks,
  });
  const input = { text: "[t1;wt-t1]\ndo the thing" };

  const verdict = await admission.beforeTool({
    tool: "session_prompt",
    sessionID: "ses_parent",
    root: "root1",
    input,
  });

  assert.equal(verdict, undefined);
  assert.match(input.text, /^\[t1;wt-t1\]/);
  assert.match(input.text, /do the thing$/);
  assert.equal(input.prompt, undefined);
});

test("session_prompt: a body without a header is refused, not admitted", async () => {
  let admitted = 0;
  const tasks = {
    async admit() {
      admitted += 1;
      return { ok: true, task: { id: "t1" } };
    },
    async release() {},
  };
  const admission = createAdmission({ config: { root: "root1" }, tasks });

  const verdict = await admission.beforeTool({
    tool: "session_prompt",
    sessionID: "ses_parent",
    root: "root1",
    input: { text: "just a plain prompt" },
  });

  // session_prompt is a dispatch primitive: no header means a refusal, never a
  // silent spawn.
  assert.equal(verdict && verdict.block, true);
  assert.match(verdict.content, /ADMISSION REFUSED/);
  assert.equal(admitted, 0);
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

test("admission records a pending dispatch after a successful admit", async () => {
  const dir = tmp();
  const brief = path.join(dir, "brief.md");
  fs.writeFileSync(brief, "# brief");
  const task = {
    id: "t-pend",
    workspace: "read",
    brief,
    worktree: { id: "wt-t-pend", path: dir, mode: "read" },
  };
  const tasks = {
    async admit() {
      return { ok: true, task };
    },
    async claim() {},
    async release() {},
  };
  const admission = createAdmission({
    config: { admission_mode: "manual", canonical_dir: dir, root: "root1" },
    tasks,
  });
  const event = {
    tool: "subagent",
    sessionID: "ses_pend_parent",
    root: "root1",
    input: { prompt: "[t-pend;wt-t-pend]\ndo the thing" },
  };

  const verdict = await admission.beforeTool(event);
  assert.equal(verdict, undefined);
  const entry = getPending("ses_pend_parent");
  assert.ok(entry, "a pending dispatch must be recorded on the parent");
  assert.equal(entry.taskId, "t-pend");
  assert.equal(entry.root, "root1");
  assert.equal(entry.worktreeId, "wt-t-pend");
});

test("prunePending drops entries older than ten minutes", () => {
  setPending("ses_old_pending", {
    taskId: "t-old",
    root: "root1",
    worktreeId: "wt-old",
    at: Date.now() - 11 * 60 * 1000,
  });

  const removed = prunePending();

  assert.ok(removed >= 1);
  assert.equal(getPending("ses_old_pending"), null);
});

test("beforeTool throws a clear error when tasks are missing, never returns silently", async () => {
  const admission = createAdmission({ config: { root: "root1" } });
  await assert.rejects(
    () => admission.beforeTool(event("[t1;wt-t1]\nx")),
    (err) => {
      assert.ok(err instanceof AdmissionUnavailableError);
      assert.equal(err.message, ADMISSION_UNAVAILABLE);
      assert.match(err.message, /board admission unavailable; restart OpenCode/);
      assert.deepEqual(err.missing, ["tasks.admit"]);
      return true;
    },
  );
});

test("loadAdmission throws when the first import fails and no module is cached", async () => {
  await assert.rejects(
    () =>
      loadAdmission({
        now: 1,
        importModule: async () => {
          throw new Error("boom");
        },
      }),
    (err) => err instanceof AdmissionUnavailableError && err.missing[0] === "module",
  );
});

test("loadAdmission rejects a module without createAdmission", async () => {
  await assert.rejects(
    () => loadAdmission({ now: 2, importModule: async () => ({ nope: true }) }),
    (err) => err instanceof AdmissionUnavailableError,
  );
});

test("loadAdmission caches the module for 5s then re-imports", async () => {
  let imports = 0;
  const modA = { createAdmission: () => "A" };
  const modB = { createAdmission: () => "B" };
  const importModule = async () => {
    imports += 1;
    return imports === 1 ? modA : modB;
  };

  assert.equal(await loadAdmission({ now: 10, importModule }), modA);
  assert.equal(imports, 1);
  // Inside the TTL window: cached, no new import.
  assert.equal(await loadAdmission({ now: 10 + ADMISSION_TTL_MS - 1, importModule }), modA);
  assert.equal(imports, 1);
  // At the TTL boundary: re-import.
  assert.equal(await loadAdmission({ now: 10 + ADMISSION_TTL_MS, importModule }), modB);
  assert.equal(imports, 2);
});

test("loadAdmission keeps the last good module when a re-import fails", async () => {
  let imports = 0;
  const modC = { createAdmission: () => "C" };
  const importModule = async () => {
    imports += 1;
    if (imports === 2) throw new Error("broken edit");
    return modC;
  };

  assert.equal(await loadAdmission({ now: 100000, importModule }), modC);
  assert.equal(await loadAdmission({ now: 100000 + ADMISSION_TTL_MS, importModule }), modC);
  assert.equal(imports, 2);
});
