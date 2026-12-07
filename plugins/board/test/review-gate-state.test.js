import test from "node:test";
import assert from "node:assert/strict";

import { createReviewGate } from "../src/gates/review-gate.js";
import { pendingReviewsFor } from "../src/gates/review-policy.js";

const SID = "ses_state";

function gate() {
  return createReviewGate({ log: () => {} });
}

function task(over = {}) {
  return {
    id: "t-work",
    status: "review",
    review_state: "requested",
    session_id: SID,
    ...over,
  };
}

test("debt is derived from the task passed as the second argument", () => {
  const g = gate();
  const out = g.beforeTool({ sessionID: SID, tool: "edit", input: {} }, task());
  assert.equal(out.block, true);
  assert.match(out.content, /REVIEW REQUIRED: t-work/);
  assert.match(out.content, /board_verdict/);
});

test("both pending states block; terminal review states do not", () => {
  const g = gate();
  for (const state of ["requested", "active"]) {
    assert.equal(g.beforeTool({ sessionID: SID, tool: "edit" }, task({ review_state: state })).block, true, state);
  }
  for (const state of ["verdict_sent", "rework", "none"]) {
    assert.equal(g.beforeTool({ sessionID: SID, tool: "edit" }, task({ review_state: state })), undefined, state);
  }
});

test("a different session is not blocked by the same task row", () => {
  const g = gate();
  assert.equal(
    g.beforeTool({ sessionID: "ses_other", tool: "edit" }, task()),
    undefined,
  );
});

test("context object with a tasks list derives board-wide debt but only own blocks", () => {
  const g = gate();
  const tasks = [
    task({ id: "t-mine" }),
    task({ id: "t-far", session_id: "ses_far", review_state: "active" }),
  ];
  const own = g.beforeTool({ sessionID: SID, tool: "shell" }, { task: task({ id: "t-mine" }), role: "worker", tasks });
  assert.equal(own.block, true);
  assert.match(own.content, /REVIEW REQUIRED: t-mine/);

  const quiet = g.beforeTool(
    { sessionID: "ses_other", tool: "shell" },
    { task: null, role: "worker", tasks },
  );
  assert.equal(quiet, undefined);
  assert.equal(pendingReviewsFor(tasks, "ses_other").total, 2);
});

test("context object role=reviewer refuses mutation and allows reads", () => {
  const g = gate();
  const ctx = { task: null, role: "reviewer", tasks: [] };
  for (const tool of ["edit", "write", "patch", "shell", "subagent", "board_task_create", "board_task_resume", "board_task_cancel"]) {
    const out = g.beforeTool({ sessionID: SID, tool }, ctx);
    assert.equal(out.block, true, tool);
    assert.match(out.content, /REVIEWER SEAT/, tool);
  }
  for (const tool of ["read", "execute", "board_read", "board_post", "board_verdict", "board_task_attach"]) {
    assert.equal(g.beforeTool({ sessionID: SID, tool }, ctx), undefined, tool);
  }
});

test("namespaced tool names resolve to the same decision", () => {
  const g = gate();
  assert.equal(g.beforeTool({ sessionID: SID, tool: "channels.channel_post" }, task()), undefined);
  assert.equal(g.beforeTool({ sessionID: SID, tool: "mcp__edit__write" }, task()).block, true);
});

test("no legacy note surface and afterTool never throws", () => {
  const g = gate();
  assert.equal("note" in g, false);
  assert.doesNotThrow(() => g.afterTool({ sessionID: SID, tool: "edit" }));
  const out = g.beforeTool({ sessionID: SID, tool: "edit" }, task());
  assert.equal(out.block, true);
  assert.deepEqual(g.pending(SID), []);
});
