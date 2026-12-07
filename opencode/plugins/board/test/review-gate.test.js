// Review gate: state-derived debt only. The old wake-text memory cases live in
// review-gate-state.test.js and review-transitions.test.js now; this file keeps
// the removal contract and the liveness integration.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createReviewGate } from "../src/gates/review-gate.js";
import { onSessionIdle } from "../src/liveness/tick.js";

const SID = "ses_review_gate_test";

test("review gate keeps no legacy note memory", () => {
  const g = createReviewGate({ log: () => {} });
  assert.equal("note" in g, false, "the inert gate.note shim is gone");
  assert.equal(typeof g.afterTool, "function");
  g.afterTool({ sessionID: SID, tool: "board_verdict" });
  assert.deepEqual(g.pending(SID), [], "afterTool records nothing");
  assert.equal(g.beforeTool({ sessionID: SID, tool: "edit" }), undefined, "no text means no debt");
});

// Minimal liveness harness: one attached running lane whose RESULT parks it in
// review through the tick idle handler.
function tickHarness() {
  const created = [];
  const transitions = [];
  const parent = {
    id: "t-parent",
    title: "Build",
    status: "running",
    review_mode: "subagent",
    created_by: "root1",
  };
  const record = {
    sessionID: "ses_parent",
    taskId: "t-parent",
    root: "root1",
    attached: true,
    started_at: 0,
    last_event_at: 0,
    lastPostAt: 0,
    taskStatus: "running",
    idle_at: 0,
  };
  const tasks = {
    get: async () => parent,
    transition: async (_root, _id, status, patch) => {
      transitions.push(status);
      parent.status = status;
      Object.assign(parent, patch || {});
    },
    list: () => [parent],
    create: async (_root, input) => {
      created.push(input);
      throw new Error("tick must not create a review task");
    },
  };
  const ctx = {
    cfg: { no_message_quiet_ms: 0, stall_idle_ms: 1e9 },
    sessions: new Map([[record.sessionID, record]]),
    store: { readBoard: async () => ({ messages: [{ task_id: "t-parent", from: "ses_parent", body: "[t-parent;wt-t-parent] RESULT: done", ts: 50000, seq: 1 }] }) },
    tasks,
    now: () => 100000,
    rootOf: () => "root1",
    rootFor: () => "root1",
    wake: async () => {},
  };
  return { ctx, created, transitions, parent };
}

test("liveness review transition parks in review without auto-opening a reviewer child", async () => {
  const { ctx, created, transitions } = tickHarness();
  await onSessionIdle(ctx, "ses_parent");
  assert.deepEqual(transitions, ["review"]);
  assert.equal(created.length, 0, "tick must not create a review task");
});
