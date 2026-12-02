// Hooks orchestrator: order and refusal semantics with fake deps.
import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "../src/hooks.js";
import { createReviewGate } from "../src/gates/review-gate.js";

class FakeToolError extends Error {}

function harness({ reviewGate, admission, statusGate } = {}) {
  const calls = [];
  const hookFns = {};
  let disposer = null;
  const ctx = {
    tool: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
      },
    },
    session: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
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
    admission:
      admission ||
      {
        beforeTool: async () => {
          calls.push("admission");
          return undefined;
        },
        afterTool: async () => undefined,
      },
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
    log: () => {},
    rootsFromStore: () => [],
    resolveRootSync: () => "root1",
    toolError: FakeToolError,
  };
  return { ctx, deps, calls, hookFns, disposer: () => disposer && disposer() };
}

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
  reviewGate.note("ses_1", "[board] REVIEW READY t-1");
  const { ctx, deps, calls, hookFns } = harness({ reviewGate });
  await registerHooks(ctx, deps);

  const event = { tool: "board_verdict", sessionID: "ses_1", input: { task_id: "t-1" } };
  await hookFns["execute.before"](event);

  assert.deepEqual(calls, ["status"]);
  assert.notEqual(event.blocked, true);
});

test("hooks: terminal task with pending review is not blocked, running task is", async () => {
  const run = async (status) => {
    const reviewGate = createReviewGate();
    reviewGate.note("ses_1", "[board] REVIEW READY t-1");
    const { ctx, deps, hookFns } = harness({ reviewGate });
    deps.tasks = { list: () => [{ session_id: "ses_1", id: "t-1", status }], get: () => null };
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

  for (const status of ["done", "cancelled", "failed"]) {
    const { refused, event } = await run(status);
    assert.equal(refused, false, `terminal status ${status} must not block`);
    assert.notEqual(event.blocked, true);
  }

  const { refused, event } = await run("running");
  assert.equal(refused, true, "non-terminal task with pending review must block");
  assert.equal(event.blocked, true);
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

test("hooks: an unexpected hook error fails open", async () => {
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

  await assert.doesNotReject(() => hookFns["execute.before"](event));
});

test("hooks: returns registrations and an abort function", async () => {
  const { ctx, deps } = harness();
  const hooks = await registerHooks(ctx, deps);

  assert.equal(hooks.registrations.length, 3);
  assert.equal(typeof hooks.abort, "function");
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
