import { test } from "node:test";
import assert from "node:assert/strict";

import { createReviewGate } from "../src/gates/review-gate.js";
import { createStatusGate } from "../src/gates/status-gate.js";

const SID = "ses_gate_order";

const STATUS_CFG = {
  cadence_every_calls: 3,
  cadence_every_ms: 0,
  cadence_block_calls: 0,
  cadence_block_ms: 1,
  cadence_repeat_ms: 60000,
};

function dueTask(over = {}) {
  return {
    id: "t-order",
    status: "running",
    last_post_at: 0,
    started_at: Date.now() - 10_000,
    created_at: Date.now() - 20_000,
    ...over,
  };
}

// Mirrors index.js hook order: review gate first, status gate only if review
// did not block.
function chain(reviewGate, statusGate) {
  return (event, task) => {
    const review = reviewGate.beforeTool(event, task);
    if (review && review.block) return { gate: "review", ...review };
    const status = statusGate.beforeTool(event, task);
    if (status && status.block) return { gate: "status", ...status };
    return undefined;
  };
}

function gates() {
  return {
    review: createReviewGate({ log: () => {} }),
    status: createStatusGate({ config: STATUS_CFG, log: () => {} }),
  };
}

test("pending review + status due: review blocks first, status is skipped", () => {
  const { review, status } = gates();
  review.note(SID, "[board] REVIEW READY t-order");
  const decide = chain(review, status);

  const verdict = decide({ sessionID: SID, tool: "edit", input: {} }, dueTask());
  assert.equal(verdict.gate, "review");
  assert.equal(verdict.block, true);
  assert.match(verdict.content, /REVIEW REQUIRED: t-order/);

  // The status gate would block on its own; the review gate pre-empts it.
  assert.equal(status.beforeTool({ sessionID: SID, tool: "edit", input: {} }, dueTask()).block, true);
});

test("status gate blocks when no review is pending", () => {
  const { review, status } = gates();
  const decide = chain(review, status);
  const verdict = decide({ sessionID: SID, tool: "edit", input: {} }, dueTask());
  assert.equal(verdict.gate, "status");
  assert.match(verdict.content, /STATUS REQUIRED: t-order/);
});

test("resolution and read tools are allowed under both gates", () => {
  const { review, status } = gates();
  review.note(SID, "[board] REVIEW READY t-order");
  const decide = chain(review, status);
  for (const tool of [
    "board_post",
    "board_verdict",
    "board_task_create",
    "board_task_cancel",
    "board_task_resume",
    "board_task_attach",
    "board_attach",
    "board_read",
    "board_digest",
    "read",
    "grep",
  ]) {
    assert.equal(decide({ sessionID: SID, tool, input: {} }, dueTask()), undefined, tool);
  }
});

test("terminal status bypasses both gates", () => {
  for (const state of ["done", "cancelled", "failed"]) {
    const { review, status } = gates();
    review.note(SID, "[board] REVIEW READY t-order");
    const decide = chain(review, status);
    const task = dueTask({ status: state });
    assert.equal(decide({ sessionID: SID, tool: "edit", input: {} }, task), undefined, state);
    assert.deepEqual(review.pending(SID), [], state);
  }
});

test("no pending review and status not due: nothing blocks", () => {
  const { review, status } = gates();
  const decide = chain(review, status);
  // Future started_at keeps elapsed negative, so the 1ms block cadence never fires.
  const fresh = dueTask({ started_at: Date.now() + 60000, created_at: Date.now() });
  assert.equal(decide({ sessionID: SID, tool: "edit", input: {} }, fresh), undefined);
});
