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
