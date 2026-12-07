// Live children keep a parent out of review: it stays idle (or running) and
// no REVIEW wake fires until the last child goes terminal.
import { test } from "node:test";
import assert from "node:assert/strict";

import { onSessionIdle } from "../src/liveness/tick.js";
import { childrenOf } from "../src/tasks/rules.js";

function harness({ messages = [], children = [] } = {}) {
  const calls = { transitions: [], wakes: [], creates: [] };
  const parent = { id: "parent", status: "running", attached: true, created_by: "root1" };
  const state = {
    order: children.map((c) => c.id),
    tasks: Object.fromEntries(children.map((c) => [c.id, c])),
  };
  const record = {
    sessionID: "ses_parent",
    taskId: "parent",
    root: "root1",
    attached: true,
    started_at: 0,
    last_event_at: 0,
    lastPostAt: 0,
    taskStatus: "running",
    idle_at: 0,
  };
  const ctx = {
    cfg: { no_message_quiet_ms: 0, stall_idle_ms: 1e9, review_wake: true },
    sessions: new Map([["ses_parent", record]]),
    store: {
      readBoard: async () => ({ messages }),
      readTasks: () => state,
    },
    tasks: {
      get: async () => parent,
      transition: async (root, id, status, patch) => {
        calls.transitions.push({ root, id, status, patch });
        parent.status = status;
      },
      create: async (root, input) => {
        calls.creates.push({ root, input });
        throw new Error("tick must not create a review task");
      },
    },
    now: () => 100000,
    rootOf: () => "root1",
    rootFor: () => "root1",
    wake: async (target, text) => {
      calls.wakes.push({ target, text });
    },
  };
  return { ctx, calls, parent, record };
}

function lastTransition(calls) {
  return calls.transitions[calls.transitions.length - 1];
}

const runningChild = { id: "kid", status: "running", parent_task_id: "parent" };
const readyChild = { id: "kid", status: "ready", parent_task_id: "parent" };
const waitingChild = { id: "kid", status: "waiting", parent_task_id: "parent" };
const doneChild = { id: "kid", status: "done", parent_task_id: "parent" };

test("childrenOf returns only non-terminal direct children", () => {
  const state = {
    order: ["a", "b", "c", "d"],
    tasks: {
      a: { id: "a", status: "running", parent_task_id: "other" },
      b: { id: "b", status: "running", parent_task_id: "p" },
      c: { id: "c", status: "done", parent_task_id: "p" },
      d: { id: "d", status: "review", parent_task_id: "p" },
    },
  };
  assert.deepEqual(childrenOf(state, "p").map((t) => t.id), ["b", "d"]);
});

test("no post: running child keeps the parent running and skips the wake", async () => {
  const { ctx, calls } = harness({ children: [runningChild] });
  await onSessionIdle(ctx, "ses_parent");
  assert.equal(lastTransition(calls).status, "running");
  assert.equal(calls.wakes.length, 0);
});

test("no post: waiting child leaves the parent idle, still no wake", async () => {
  const { ctx, calls } = harness({ children: [waitingChild] });
  await onSessionIdle(ctx, "ses_parent");
  assert.equal(lastTransition(calls).status, "idle");
  assert.equal(calls.wakes.length, 0);
});

test("no post: terminal children do not block review", async () => {
  const { ctx, calls } = harness({ children: [doneChild] });
  await onSessionIdle(ctx, "ses_parent");
  assert.equal(lastTransition(calls).status, "review");
  assert.equal(calls.wakes.length, 1);
  assert.equal(calls.creates.length, 0, "tick must not create a review task");
});

test("status post: a running child keeps the parent out of review", async () => {
  const { ctx, calls } = harness({
    messages: [{ task_id: "parent", seq: 1, body: "INFO still working", ts: 90000 }],
    children: [runningChild],
  });
  await onSessionIdle(ctx, "ses_parent");
  assert.equal(lastTransition(calls).status, "running");
  assert.equal(calls.wakes.length, 0);
});

test("status post: ready child parks the parent idle", async () => {
  const { ctx, calls } = harness({
    messages: [{ task_id: "parent", seq: 1, body: "INFO still working", ts: 90000 }],
    children: [readyChild],
  });
  await onSessionIdle(ctx, "ses_parent");
  assert.equal(lastTransition(calls).status, "idle");
  assert.equal(calls.wakes.length, 0);
});
