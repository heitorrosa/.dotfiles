// Hooks orchestrator: order and refusal semantics with fake deps.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { registerHooks, isDispatch } from "../src/hooks.js";
import { admissionLogPath } from "../src/load-state.js";
import { AdmissionUnavailableError, ADMISSION_UNAVAILABLE } from "../src/admission/index.js";
import { createReviewGate } from "../src/gates/review-gate.js";
import { BoardStore } from "../src/store.js";

// Keep this file's logging in a temp dir, never the production board logs.
const savedLogEnv = {
  BOARD_HOOK_TRACE_LOG: process.env.BOARD_HOOK_TRACE_LOG,
  BOARD_ADMISSION_LOG: process.env.BOARD_ADMISSION_LOG,
};
let logDir;
beforeEach(() => {
  delete globalThis.__BOARD_HOOKS_REGISTRY__;
  logDir = fs.mkdtempSync(path.join(os.tmpdir(), "hooks-logs-"));
  process.env.BOARD_HOOK_TRACE_LOG = path.join(logDir, "hook-trace.log");
  process.env.BOARD_ADMISSION_LOG = path.join(logDir, "admission.log");
});
afterEach(() => {
  delete globalThis.__BOARD_HOOKS_REGISTRY__;
  for (const [key, value] of Object.entries(savedLogEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  fs.rmSync(logDir, { recursive: true, force: true });
});

class FakeToolError extends Error {
  constructor(opts) {
    super(typeof opts === "string" ? opts : opts && opts.message);
  }
}

// The dispatch-time loadAdmission caches its module for 5s, so the fake module
// must resolve the admission for the test currently running.
let activeAdmission = null;

function harness({ reviewGate, admission, statusGate } = {}) {
  const calls = [];
  const hookFns = {};
  let disposer = null;
  let hookCalls = 0;
  let disposeCount = 0;
  const registration = () => ({
    dispose: async () => {
      disposeCount += 1;
    },
  });
  const fakeAdmission =
    admission ||
    {
      beforeTool: async () => {
        calls.push("admission");
        return undefined;
      },
      afterTool: async () => undefined,
    };
  activeAdmission = fakeAdmission;
  const ctx = {
    tool: {
      hook: async (name, fn) => {
        hookCalls += 1;
        hookFns[name] = fn;
        return registration();
      },
    },
    session: {
      hook: async (name, fn) => {
        hookCalls += 1;
        hookFns[name] = fn;
        return registration();
      },
    },
    event: {
      subscribe: async function* (opts) {
        disposer = () => opts && opts.signal && opts.signal.abort();
      },
    },
  };
  const deps = {
    config: { root: "root1" },
    store: {},
    tasks: { list: () => [], get: () => null },
    liveness: {
      ingest() {},
      seed() {},
      snapshot: () => null,
      onSessionIdle: async () => {},
    },
    admission: fakeAdmission,
    reviewGate:
      reviewGate ||
      {
        beforeTool: () => {
          calls.push("review");
          return undefined;
        },
        afterTool() {},
      },
    statusGate:
      statusGate ||
      {
        beforeTool: () => {
          calls.push("status");
          return undefined;
        },
        afterTool: () => false,
        dispose() {},
      },
    wake: async () => {},
    // Keep the unit harness on the injected fake: reloading the real admission
    // is exercised in production, this suite tests the hook order around it.
    importAdmission: async () => ({ createAdmission: () => activeAdmission }),
    log: () => {},
    rootsFromStore: () => [],
    resolveRootSync: () => "root1",
    toolError: FakeToolError,
  };
  return {
    ctx,
    deps,
    calls,
    hookFns,
    get hookCalls() {
      return hookCalls;
    },
    get disposeCount() {
      return disposeCount;
    },
    disposer: () => disposer && disposer(),
  };
}

test("hooks: isDispatch recognizes session_prompt bodies in input.text", () => {
  assert.equal(isDispatch({ tool: "session_prompt", input: { text: "[t-abc;wt-t-abc] go" } }), true);
  assert.equal(isDispatch({ tool: "session_prompt", input: { text: "\n\n[t-abc;wt-t-abc] go" } }), true);
  // session_prompt is a dispatch primitive: headerless calls must be refused,
  // not spawned silently.
  assert.equal(isDispatch({ tool: "session_prompt", input: { text: "plain prompt" } }), true);
  assert.equal(isDispatch({ tool: "session_prompt", input: {} }), true);
  assert.equal(isDispatch({ tool: "subagent", input: {} }), true);
  assert.equal(isDispatch({ tool: "bash", input: { prompt: "[t-abc;wt-t-abc] go" } }), true);
  assert.equal(isDispatch({ tool: "bash", input: { prompt: "echo hi" } }), false);
  // A header on line 3 (within the first five non-empty lines) is a dispatch.
  assert.equal(
    isDispatch({ tool: "task", input: { prompt: "line one\n\nline two\n[t-abc;wt-t-abc] go" } }),
    true,
  );
});

test("hooks: a session_prompt with a header body is admitted", async () => {
  const { ctx, deps, calls, hookFns } = harness();
  await registerHooks(ctx, deps);

  await hookFns["execute.before"]({
    tool: "session_prompt",
    sessionID: "ses_1",
    input: { text: "[t-abc;wt-t-abc] go" },
  });

  assert.ok(calls.includes("admission"), "a header body must trigger admission");
});

test("hooks: a session_prompt without a header is sent to admission", async () => {
  const { ctx, deps, calls, hookFns } = harness();
  await registerHooks(ctx, deps);

  await hookFns["execute.before"]({
    tool: "session_prompt",
    sessionID: "ses_1",
    input: { text: "plain prompt" },
  });

  // session_prompt is a dispatch primitive: admission must run so the
  // headerless call is refused, not spawned silently.
  assert.equal(calls.includes("admission"), true, "a headerless body must reach admission");
});

test("hooks: review blocks before admission", async () => {
  const { ctx, deps, calls, hookFns } = harness({
    reviewGate: {
      beforeTool: () => {
        calls.push("review");
        return { block: true, content: "review required" };
      },
      afterTool() {},
    },
  });
  await registerHooks(ctx, deps);
  const event = { tool: "subagent", sessionID: "ses_1", input: {} };

  await assert.rejects(() => hookFns["execute.before"](event), (e) => e instanceof FakeToolError);

  assert.equal(event.blocked, true);
  assert.equal(event.blockReason, "review required");
  assert.deepEqual(calls, ["review"]);
});

test("hooks: status gate runs last", async () => {
  const { ctx, deps, calls, hookFns } = harness();
  await registerHooks(ctx, deps);
  const event = { tool: "subagent", sessionID: "ses_1", input: {} };

  await hookFns["execute.before"](event);

  assert.deepEqual(calls, ["review", "admission", "status"]);
});

test("hooks: a review block still allows board_verdict", async () => {
  const reviewGate = createReviewGate();
  const { ctx, deps, calls, hookFns } = harness({ reviewGate });
  // The verdict surface belongs to the review seat; ses_1 holds it on t-1.
  deps.tasks = {
    list: () => [
      { id: "t-1", status: "review", review_state: "requested", reviewer_session_id: "ses_1" },
    ],
    get: () => null,
  };
  await registerHooks(ctx, deps);

  const event = { tool: "board_verdict", sessionID: "ses_1", input: { task_id: "t-1" } };
  await hookFns["execute.before"](event);

  assert.deepEqual(calls, ["status"]);
  assert.notEqual(event.blocked, true);
});

test("hooks: the role gate refuses a worker verdict and an unbound task create", async () => {
  const { ctx, deps, hookFns } = harness();
  deps.tasks = {
    list: () => [{ id: "t1", session_id: "ses_w", status: "running" }],
    get: () => null,
  };
  await registerHooks(ctx, deps);

  const verdict = { tool: "board_verdict", sessionID: "ses_w", input: { task_id: "t1" } };
  await assert.rejects(
    () => hookFns["execute.before"](verdict),
    (e) => e instanceof FakeToolError && /ROLE DENIED/.test(e.message),
  );
  assert.equal(verdict.blocked, true);

  const post = { tool: "board_post", sessionID: "ses_w", input: {} };
  await hookFns["execute.before"](post);
  assert.notEqual(post.blocked, true, "a worker may still report");

  const create = { tool: "board_task_create", sessionID: "ses_unbound", input: {} };
  await assert.rejects(
    () => hookFns["execute.before"](create),
    (e) => e instanceof FakeToolError && /ROLE DENIED/.test(e.message),
  );

  const read = { tool: "board_read", sessionID: "ses_unbound", input: {} };
  await hookFns["execute.before"](read);
  assert.notEqual(read.blocked, true, "reading stays open to an unbound session");
});

test("hooks: terminal task with pending review is not blocked, review task is", async () => {
  const run = async (status) => {
    delete globalThis.__BOARD_HOOKS_REGISTRY__;
    const reviewGate = createReviewGate();
    const { ctx, deps, hookFns } = harness({ reviewGate });
    deps.tasks = {
      list: () => [{ session_id: "ses_1", id: "t-1", status, review_state: "requested" }],
      get: () => null,
    };
    await registerHooks(ctx, deps);
    const event = { tool: "subagent", sessionID: "ses_1", input: {} };
    let refused = false;
    try {
      await hookFns["execute.before"](event);
    } catch (e) {
      if (!(e instanceof FakeToolError)) throw e;
      refused = true;
    }
    return { refused, event };
  };

  for (const status of ["done", "cancelled", "failed", "running"]) {
    const { refused, event } = await run(status);
    assert.equal(refused, false, `status ${status} is not in review and must not block`);
    assert.notEqual(event.blocked, true);
  }

  const { refused, event } = await run("review");
  assert.equal(refused, true, "a task in pending review must block");
  assert.equal(event.blocked, true);
});

test("hooks: identity falls back to store roots when rootFor is null", async () => {
  const reviewGate = createReviewGate();
  const { ctx, deps, hookFns } = harness({ reviewGate });
  let written = null;
  deps.config = { root: null };
  deps.resolveRootSync = () => null;
  deps.rootsFromStore = () => ["rootX", "rootY"];
  deps.store = { writeBind: (bind) => { written = bind; } };
  deps.tasks = {
    list: (root) =>
      root === "rootY"
        ? [{ id: "t-1", session_id: "ses_orphan", status: "review", review_state: "requested" }]
        : [],
    get: () => null,
  };
  await registerHooks(ctx, deps);

  const event = { tool: "edit", sessionID: "ses_orphan", input: {} };
  await assert.rejects(() => hookFns["execute.before"](event), (e) => e instanceof FakeToolError);

  assert.equal(event.blocked, true);
  assert.match(event.blockReason, /REVIEW REQUIRED/);
  assert.ok(written && written.ses_orphan === "rootY", "fallback must bind the session to its root");
});

test("hooks: identity fallback resolves a reviewer seat and blocks mutation", async () => {
  const reviewGate = createReviewGate();
  const { ctx, deps, hookFns } = harness({ reviewGate });
  deps.config = { root: null };
  deps.resolveRootSync = () => null;
  deps.rootsFromStore = () => ["rootX"];
  deps.tasks = {
    list: (root) =>
      root === "rootX"
        ? [{ id: "t-2", status: "review", reviewer_session_ids: ["ses_rev"] }]
        : [],
    get: () => null,
  };
  await registerHooks(ctx, deps);

  const event = { tool: "write", sessionID: "ses_rev", input: {} };
  await assert.rejects(() => hookFns["execute.before"](event), (e) => e instanceof FakeToolError);
  assert.equal(event.blocked, true);
  assert.match(event.blockReason, /REVIEWER SEAT/);
});

test("hooks: identity fallback with no match returns null without blocking", async () => {
  const reviewGate = createReviewGate();
  const { ctx, deps, hookFns } = harness({ reviewGate });
  deps.config = { root: null };
  deps.resolveRootSync = () => null;
  deps.rootsFromStore = () => ["rootX"];
  deps.tasks = { list: () => [], get: () => null };
  await registerHooks(ctx, deps);

  const event = { tool: "edit", sessionID: "ses_none", input: {} };
  await hookFns["execute.before"](event);
  assert.notEqual(event.blocked, true);
});

test("hooks: a non-subagent tool with a header prompt is admitted", async () => {
  const { ctx, deps, calls, hookFns } = harness();
  await registerHooks(ctx, deps);

  await hookFns["execute.before"]({
    tool: "task",
    sessionID: "ses_1",
    input: { prompt: "[t-abc;wt-t-abc] go" },
  });

  assert.ok(calls.includes("admission"), "a header prompt must trigger admission");
});

test("hooks: a non-subagent tool without a header prompt is not admitted", async () => {
  const { ctx, deps, calls, hookFns } = harness();
  await registerHooks(ctx, deps);

  await hookFns["execute.before"]({
    tool: "bash",
    sessionID: "ses_1",
    input: { prompt: "echo hi" },
  });

  assert.equal(calls.includes("admission"), false, "ordinary tools must not be admitted");
});

test("hooks: an unexpected hook error fails closed", async () => {
  const { ctx, deps, hookFns } = harness({
    admission: {
      beforeTool: async () => {
        throw new Error("admission exploded");
      },
      afterTool: async () => undefined,
    },
  });
  await registerHooks(ctx, deps);
  const event = { tool: "subagent", sessionID: "ses_1", input: {} };

  await assert.rejects(
    () => hookFns["execute.before"](event),
    (e) => e instanceof FakeToolError && /admission exploded/.test(e.message),
  );
  assert.equal(event.blocked, true);
});

test("hooks: admission unavailable refuses the subagent call", async () => {
  const { ctx, deps, hookFns } = harness({
    admission: {
      beforeTool: async () => {
        throw new AdmissionUnavailableError(["tasks.admit"]);
      },
      afterTool: async () => undefined,
    },
  });
  await registerHooks(ctx, deps);
  const event = { tool: "subagent", sessionID: "ses_1", input: {} };

  await assert.rejects(
    () => hookFns["execute.before"](event),
    (e) => e instanceof FakeToolError && e.message === ADMISSION_UNAVAILABLE,
  );
  assert.equal(event.blocked, true);
  assert.equal(event.blockReason, ADMISSION_UNAVAILABLE);
});

const blockIdentity = (root) => ({ root, taskId: "t-" + root, worktreeId: "wt-" + root });

test("hooks: a second registerHooks for the same root replaces the first", async () => {
  const h = harness();
  h.deps.liveness.snapshot = () => blockIdentity("root1");
  const first = await registerHooks(h.ctx, h.deps);
  const second = await registerHooks(h.ctx, h.deps);

  assert.equal(h.hookCalls, 6, "each setup registers execute.before, execute.after, and context");
  assert.equal(first.registrations.length, 3);
  assert.equal(second.registrations.length, 3);
  assert.equal(h.disposeCount, 3, "the first setup's three registrations are disposed, not skipped");

  const event = { sessionID: "ses_1", system: [] };
  await h.hookFns["context"](event);
  assert.match(event.system.map((p) => p.text).join("\n"), /<board>/);
});

test("hooks: different roots each keep their own live hooks", async () => {
  const a = harness();
  a.deps.config = { root: "rootA" };
  a.deps.liveness.snapshot = () => blockIdentity("rootA");
  const b = harness();
  b.deps.config = { root: "rootB" };
  b.deps.liveness.snapshot = () => blockIdentity("rootB");

  await registerHooks(a.ctx, a.deps);
  await registerHooks(b.ctx, b.deps);

  assert.equal(a.disposeCount, 0, "registering rootB must not dispose rootA");
  assert.equal(b.disposeCount, 0, "registering rootB starts with nothing to dispose");

  const eventA = { sessionID: "ses_a", system: [] };
  await a.hookFns["context"](eventA);
  const eventB = { sessionID: "ses_b", system: [] };
  await b.hookFns["context"](eventB);
  assert.match(eventA.system.map((p) => p.text).join("\n"), /root=rootA/);
  assert.match(eventB.system.map((p) => p.text).join("\n"), /root=rootB/);
});

test("hooks: a re-register after dispose still delivers the board block", async () => {
  const h = harness();
  h.deps.liveness.snapshot = () => blockIdentity("root1");
  const first = await registerHooks(h.ctx, h.deps);
  await first.dispose();
  assert.equal(h.disposeCount, 3, "dispose tears down all three registrations");

  const second = await registerHooks(h.ctx, h.deps);
  assert.equal(second.registrations.length, 3);
  const event = { sessionID: "ses_1", system: [] };
  await h.hookFns["context"](event);
  assert.match(event.system.map((p) => p.text).join("\n"), /root=root1/);
});

test("hooks: returns registrations and an abort function", async () => {
  const { ctx, deps } = harness();
  const hooks = await registerHooks(ctx, deps);

  assert.equal(hooks.registrations.length, 3);
  assert.equal(typeof hooks.abort, "function");
  assert.equal(typeof hooks.dispose, "function");
  assert.doesNotThrow(() => hooks.abort());
});

test("hooks: after hook attaches an unbound task from the child result", async () => {
  const { ctx, deps, hookFns } = harness();
  const calls = [];
  let current = { id: "t1", status: "running", attached: false, session_id: null };
  deps.tasks = {
    list: () => [current],
    get: () => current,
    async bindSession(root, id, sid) {
      calls.push(`bind:${root}:${id}:${sid}`);
      current = { ...current, session_id: sid };
      return current;
    },
    async attach(root, id, sid) {
      calls.push(`attach:${root}:${id}:${sid}`);
      current = { ...current, session_id: sid, attached: true };
      return current;
    },
  };

  await registerHooks(ctx, deps);
  await hookFns["execute.after"]({
    tool: "subagent",
    sessionID: "ses_parent",
    input: { prompt: "[t1;wt-t1] do the work" },
    result: { state: "completed", output: { sessionID: "ses_child" } },
    status: "completed",
  });

  assert.ok(calls.includes("bind:root1:t1:ses_child"), "bindSession must run with root/task/session");
  assert.ok(calls.includes("attach:root1:t1:ses_child"), "attach must run with root/task/session");
  assert.equal(current.attached, true);
});

test("hooks: after hook does not re-attach an already attached task", async () => {
  const { ctx, deps, hookFns } = harness();
  const calls = [];
  const current = { id: "t1", status: "running", attached: true, session_id: "ses_child" };
  deps.tasks = {
    list: () => [current],
    get: () => current,
    async bindSession(root, id, sid) {
      calls.push(`bind:${root}:${id}:${sid}`);
      return current;
    },
    async attach(root, id, sid) {
      calls.push(`attach:${root}:${id}:${sid}`);
      return current;
    },
  };

  await registerHooks(ctx, deps);
  await hookFns["execute.after"]({
    tool: "subagent",
    sessionID: "ses_parent",
    input: { prompt: "[t1;wt-t1] do the work" },
    result: { state: "completed", output: { sessionID: "ses_child" } },
    status: "completed",
  });

  assert.deepEqual(calls, []);
});

test("hooks: subagent result binds the task when auto attach update throws", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hooks-bind-"));
  const { ctx, deps, hookFns } = harness();
  let current = {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "running",
    attached: false,
    session_id: null,
    workspace: "direct",
    worktree: { id: "wt-t1", path: dir },
  };
  deps.tasks = {
    list: () => [current],
    get: () => current,
    async bindSession(_root, _id, sessionID) {
      current = { ...current, session_id: sessionID };
      return current;
    },
    async claim() {
      return current;
    },
    async attach(_root, _id, sessionID) {
      current = { ...current, session_id: sessionID, attached: true };
      return current;
    },
    addPost: async () => {},
  };
  ctx.session.get = async () => ({ directory: dir });
  ctx.session.move = async () => {};
  ctx.session.update = async () => {
    throw new Error("update denied");
  };
  const seeded = [];
  deps.liveness.seed = (sessionID) => seeded.push(sessionID);

  await registerHooks(ctx, deps);
  await hookFns["execute.after"]({
    tool: "subagent",
    sessionID: "ses_parent",
    input: { prompt: "[t1;wt-t1] do the work" },
    result: { content: [{ type: "text", text: "done sessionID: ses_child" }] },
    status: "running",
  });

  assert.equal(current.session_id, "ses_child");
  assert.ok(seeded.includes("ses_child"));
});

test("hooks: completed tool call with a background child still attaches and binds", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hooks-bg-"));
  const { ctx, deps, hookFns } = harness();
  let current = {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "running",
    attached: false,
    session_id: null,
    workspace: "direct",
    worktree: { id: "wt-t1", path: dir },
  };
  deps.tasks = {
    list: () => [current],
    get: () => current,
    async bindSession(_root, _id, sessionID) {
      current = { ...current, session_id: sessionID };
      return current;
    },
    async claim() {
      return current;
    },
    async attach(_root, _id, sessionID) {
      current = { ...current, session_id: sessionID, attached: true };
      return current;
    },
    addPost: async () => {},
  };
  ctx.session.get = async () => ({ directory: dir });
  ctx.session.move = async () => {};
  ctx.session.update = async () => {
    throw new Error("update denied");
  };
  const seeded = [];
  deps.liveness.seed = (sessionID) => seeded.push(sessionID);

  await registerHooks(ctx, deps);
  await hookFns["execute.after"]({
    tool: "subagent",
    sessionID: "ses_parent",
    input: { prompt: "[t1;wt-t1] do the work" },
    result: {
      content: [
        { type: "text", text: "The subagent is working in the background (sessionID: ses_child)" },
      ],
    },
    status: "completed",
  });

  // The after hook now attaches directly from the result, before admission,
  // so the task is bound and attached even when session.update fails.
  assert.equal(current.attached, true, "the background child must be attached");
  assert.equal(current.session_id, "ses_child");
  assert.ok(seeded.includes("ses_child"));
});

test("hooks: after hook writes the child bind so it resolves as a participant", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hooks-bindfile-"));
  const store = new BoardStore({ dir });
  const { ctx, deps, hookFns } = harness();
  deps.store = store;
  let current = { id: "t1", status: "running", attached: false, session_id: null };
  deps.tasks = {
    list: () => [current],
    get: () => current,
    async bindSession(_root, _id, sid) {
      current = { ...current, session_id: sid };
      return current;
    },
    async attach(_root, _id, sid) {
      current = { ...current, session_id: sid, attached: true };
      return current;
    },
  };

  await registerHooks(ctx, deps);
  await hookFns["execute.after"]({
    tool: "subagent",
    sessionID: "ses_parent",
    input: { prompt: "[t1;wt-t1] do the work" },
    result: { state: "completed", output: { sessionID: "ses_child" } },
    status: "completed",
  });

  assert.equal(store.readBind().ses_child, "root1", "attach must write the child bind");
  assert.equal(store.isCallerAuthorized("root1", "ses_child"), true);
});

test("hooks: a nested child inherits the parent root, writes a bind, and is admitted", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hooks-inherit-"));
  const seen = [];
  const { ctx, deps, hookFns } = harness({
    admission: {
      beforeTool: async (event) => {
        seen.push(event.root);
        return undefined;
      },
      afterTool: async () => undefined,
    },
  });
  // No explicit config.root: resolution is bind-only, so the grandchild starts
  // with no root and must inherit one from its chain.
  deps.config = { root: null };
  deps.resolveRootSync = (sid) => (sid === "ses_parent" ? "root1" : null);
  deps.store = new BoardStore({ dir });
  const grandchild = "ses_grandchild_" + Date.now();
  ctx.session.get = async ({ sessionID }) =>
    sessionID === grandchild
      ? { parentID: "ses_mid" }
      : sessionID === "ses_mid"
        ? { parentID: "ses_parent" }
        : {};

  await registerHooks(ctx, deps);
  await hookFns["execute.before"]({
    tool: "subagent",
    sessionID: grandchild,
    input: { prompt: "[t1;wt-t1] go" },
  });

  assert.deepEqual(seen, ["root1"], "admission must receive the inherited root");
  assert.equal(deps.store.readBind()[grandchild], "root1", "the child bind must be written");
  const info = fs
    .readFileSync(admissionLogPath(), "utf8")
    .split("\n")
    .filter((l) => l.includes(grandchild) && l.includes('"level":"INFO"'));
  assert.equal(info.length, 1, "exactly one INFO inheritance line is written");
  assert.match(info[0], /"msg":"root inherited from parent chain"/);
  assert.match(info[0], /"via":"ses_parent"/);
});

test("hooks: a dispatch with no resolvable root after the walk is refused loudly", async () => {
  let admitted = 0;
  const { ctx, deps, hookFns } = harness({
    admission: {
      beforeTool: async () => {
        admitted += 1;
        return undefined;
      },
      afterTool: async () => undefined,
    },
  });
  deps.config = { root: null };
  deps.resolveRootSync = () => null;
  ctx.session.get = async () => ({});
  await registerHooks(ctx, deps);
  const event = { tool: "subagent", sessionID: "ses_orphan", input: { prompt: "[t1;wt-t1] go" } };

  await assert.rejects(
    () => hookFns["execute.before"](event),
    (e) => e instanceof FakeToolError && /ADMISSION REFUSED: no board root/.test(e.message),
  );
  assert.equal(event.blocked, true);
  assert.match(event.blockReason, /after walking 4 parent hops/);
  assert.equal(admitted, 0, "admission must never run without a root");
});

function pendingHarness({ list, pending_nudge_ms = 60000 } = {}) {
  const h = harness();
  h.deps.config = { root: "root1", pending_nudge_ms };
  h.deps.tasks = { list: () => list, get: () => null };
  return h;
}

test("hooks: board_* tool result buffers the pending footer for the context event", async () => {
  const old = Date.now() - 120_000;
  const { ctx, deps, hookFns } = pendingHarness({
    list: [{ id: "t1", status: "ready", updated_at: old }],
  });
  await registerHooks(ctx, deps);
  const result = { content: "task list" };
  await hookFns["execute.after"]({
    tool: "board_task_list",
    sessionID: "ses_1",
    status: "completed",
    result,
  });
  assert.equal(result.content, "task list", "the footer must not leak into the tool result");
  const event = { sessionID: "ses_1", system: [] };
  await hookFns["context"](event);
  assert.ok(
    event.system
      .map((p) => p.text)
      .join("\n")
      .endsWith("[board] 1 pending task(s); post a verdict or resume them."),
  );
});

test("hooks: board_* tool result buffers the review-debt footer once", async () => {
  const old = Date.now() - 11 * 60000;
  const { ctx, deps, hookFns } = pendingHarness({
    list: [
      { id: "t-new", status: "review", review_state: "requested", session_id: "ses_1", created_at: Date.now() - 60000 },
      { id: "t-old", status: "review", review_state: "requested", session_id: "ses_1", created_at: old },
    ],
  });
  await registerHooks(ctx, deps);
  const result = { content: "ok" };
  await hookFns["execute.after"]({
    tool: "board_task_list",
    sessionID: "ses_1",
    status: "completed",
    result,
  });
  assert.equal(result.content, "ok", "the footer must not leak into the tool result");
  const event = { sessionID: "ses_1", system: [] };
  await hookFns["context"](event);
  const injected = event.system.map((p) => p.text).join("\n");
  const line = "[board] 2 review(s) awaiting verdict; oldest t-old. Post board_verdict or dispatch the reviewer.";
  assert.ok(injected.endsWith(line));
  assert.equal(injected.split("review(s) awaiting verdict").length - 1, 1);
});

test("hooks: the status nudge follows the context channel, not the tool result", async () => {
  const { ctx, deps, hookFns } = harness({
    statusGate: { beforeTool: () => undefined, afterTool: () => true, dispose() {} },
  });
  deps.tasks = { list: () => [{ id: "t1", session_id: "ses_1", status: "running" }], get: () => null };
  await registerHooks(ctx, deps);
  const result = { content: "shell output" };
  await hookFns["execute.after"]({ tool: "bash", sessionID: "ses_1", status: "completed", result });
  assert.equal(result.content, "shell output", "the nudge must not leak into the tool result");
  const event = { sessionID: "ses_1", system: [] };
  await hookFns["context"](event);
  assert.match(event.system.map((p) => p.text).join("\n"), /STATUS due: post STATUS now \(done, next, blocker\)\./);
});

test("hooks: non-board tools never get the pending footer", async () => {
  const old = Date.now() - 120_000;
  const { ctx, deps, hookFns } = pendingHarness({
    list: [{ id: "t1", status: "ready", updated_at: old }],
  });
  await registerHooks(ctx, deps);
  const result = { content: "shell output" };
  await hookFns["execute.after"]({
    tool: "bash",
    sessionID: "ses_1",
    status: "completed",
    result,
  });
  assert.equal(result.content, "shell output");
});

test("hooks: no footer when the count is zero or the nudge is off", async () => {
  const fresh = pendingHarness({
    list: [{ id: "t1", status: "ready", updated_at: Date.now() }],
  });
  delete globalThis.__BOARD_HOOKS_LIVE__;
  await registerHooks(fresh.ctx, fresh.deps);
  const result = { content: "task list" };
  await fresh.hookFns["execute.after"]({
    tool: "board_task_list",
    sessionID: "ses_1",
    status: "completed",
    result,
  });
  assert.doesNotMatch(result.content, /pending task\(s\)/);

  const off = pendingHarness({
    list: [{ id: "t1", status: "ready", updated_at: 1 }],
    pending_nudge_ms: 0,
  });
  delete globalThis.__BOARD_HOOKS_LIVE__;
  await registerHooks(off.ctx, off.deps);
  const offResult = { content: "task list" };
  await off.hookFns["execute.after"]({
    tool: "board_task_list",
    sessionID: "ses_1",
    status: "completed",
    result: offResult,
  });
  assert.doesNotMatch(offResult.content, /pending task\(s\)/);
});

test("hooks: an admission block sets event.blocked and throws", async () => {
  const { ctx, deps, hookFns } = harness({
    admission: {
      beforeTool: async () => ({ block: true, content: "[board] ADMISSION REFUSED: nope" }),
      afterTool: async () => undefined,
    },
  });
  await registerHooks(ctx, deps);
  const event = { tool: "subagent", sessionID: "ses_1", input: { prompt: "[t1;wt-t1] go" } };

  await assert.rejects(() => hookFns["execute.before"](event), (e) => e instanceof FakeToolError);
  assert.equal(event.blocked, true);
  assert.match(event.blockReason, /ADMISSION REFUSED/);
});

test("hooks: a child's first call attaches the parent's pending dispatch", async () => {
  const { setPending, getPending, takePendingForParent, hasPending } = await import(
    "../src/admission/index.js"
  );
  const { ctx, deps, hookFns } = harness({
    admission: {
      beforeTool: async () => undefined,
      afterTool: async () => undefined,
      takePendingForParent,
      hasPending,
    },
  });
  const calls = [];
  let current = { id: "t1", status: "running", attached: false, session_id: null };
  deps.tasks = {
    list: () => [current],
    get: () => current,
    async bindSession(root, id, sid) {
      calls.push(`bind:${root}:${id}:${sid}`);
      current = { ...current, session_id: sid };
      return current;
    },
    async attach(root, id, sid) {
      calls.push(`attach:${root}:${id}:${sid}`);
      current = { ...current, session_id: sid, attached: true };
      return current;
    },
  };
  deps.store = new BoardStore({ dir: fs.mkdtempSync(path.join(os.tmpdir(), "hooks-det-")) });
  ctx.session.get = async ({ sessionID }) =>
    sessionID === "ses_child" ? { parentID: "ses_parent" } : {};

  setPending("ses_parent", { taskId: "t1", root: "root1", worktreeId: "wt-t1", at: Date.now() });
  await registerHooks(ctx, deps);
  await hookFns["execute.before"]({ tool: "bash", sessionID: "ses_child", input: {} });

  assert.ok(calls.includes("bind:root1:t1:ses_child"), "the child must be bound");
  assert.ok(calls.includes("attach:root1:t1:ses_child"), "the child must be attached");
  assert.equal(current.attached, true);
  assert.equal(getPending("ses_parent"), null, "the pending entry must be consumed");
  assert.equal(deps.store.readBind().ses_child, "root1", "the child bind must be written");
});

function reviewAutoHarness(overrides = {}) {
  const reviewGate = createReviewGate({ log: () => {} });
  const h = harness({ reviewGate });
  const created = [];
  const tasks = [
    {
      id: "t1",
      title: "Work one",
      status: "review",
      review_state: "requested",
      review_mode: "subagent",
      session_id: "ses_child",
      parent_task_id: null,
      ...overrides.task,
    },
  ];
  h.deps.tasks = {
    list: () => tasks,
    get: (_root, id) => tasks.find((t) => t.id === id) || null,
    async create(root, args) {
      const task = { ...args, id: "t-review", status: "ready", root };
      created.push({ root, args, task });
      tasks.push(task);
      return task;
    },
  };
  h.reviewGate = reviewGate;
  h.created = created;
  h.tasks = tasks;
  return h;
}

const resultPost = {
  tool: "board_post",
  sessionID: "ses_parent",
  taskId: "t1",
  input: { type: "RESULT", content: "done" },
  result: { content: "done" },
  status: "completed",
};

test("hooks: a RESULT no longer auto-creates a reviewer task", async () => {
  const h = reviewAutoHarness();
  await registerHooks(h.ctx, h.deps);

  await h.hookFns["execute.after"]({ ...resultPost });

  assert.equal(h.created.length, 0, "no reviewer task is created automatically");
  const blocked = h.reviewGate.beforeTool(
    { sessionID: "ses_child", tool: "subagent", input: {} },
    h.tasks[0],
  );
  assert.equal(blocked.block, true, "the review gate still blocks the parent");
  assert.doesNotMatch(blocked.content, /is ready to dispatch/);
});

