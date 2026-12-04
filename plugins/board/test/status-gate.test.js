import { test } from "node:test";
import assert from "node:assert/strict";

import { createStatusGate, STATUS_NUDGE_TEXT } from "../src/gates/status-gate.js";

const CFG = {
  cadence_every_calls: 3,
  cadence_every_ms: 0,
  cadence_block_calls: 2,
  cadence_block_ms: 0,
  cadence_repeat_ms: 60000,
};

function task(over = {}) {
  return {
    id: "t-gate",
    status: "running",
    last_post_at: 0,
    started_at: 2000,
    created_at: 1000,
    ...over,
  };
}

function gate(over = {}) {
  return createStatusGate({ config: { ...CFG, ...over }, log: () => {} });
}

function call(g, t, tool = "shell") {
  return g.afterTool({ sessionID: "ses_a", tool, status: "completed" }, t);
}

test("no nudge before threshold", () => {
  const g = gate();
  const t = task();
  assert.equal(call(g, t), false);
  assert.equal(call(g, t), false);
});

test("nudge once at threshold", () => {
  const g = gate();
  const t = task();
  call(g, t);
  call(g, t);
  assert.equal(call(g, t), true);
  assert.match(STATUS_NUDGE_TEXT, /STATUS due: post STATUS now \(done, next, blocker\)\./);
});

test("no reset just because a nudge was appended", () => {
  const g = gate();
  const t = task();
  call(g, t);
  call(g, t);
  assert.equal(call(g, t), true);
  // Same task object, last_post_at unchanged: the nudge did not reset the count.
  assert.equal(g._state.get("ses_a").calls, 3);
  assert.equal(call(g, t), false);
  assert.equal(g._state.get("ses_a").calls, 4);
});

test("a real board post resets the count", () => {
  const g = gate();
  const t = task();
  call(g, t);
  call(g, t);
  assert.equal(call(g, t), true);
  const posted = task({ last_post_at: Date.now() });
  g.afterTool({ sessionID: "ses_a", tool: "board_post", status: "completed" }, posted);
  assert.equal(g._state.get("ses_a").calls, 0);
  assert.equal(call(g, posted), false);
  assert.equal(call(g, posted), false);
  assert.equal(call(g, posted), true);
});

test("block at block threshold", () => {
  const g = gate();
  const t = task();
  call(g, t);
  call(g, t);
  const v = g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, t);
  assert.equal(v.block, true);
  assert.equal(v.content, "[board] STATUS REQUIRED: t-gate. Post STATUS via board_post, then continue.");
});

test("allowed read_shell and board_post while blocked", () => {
  const g = gate();
  const t = task();
  call(g, t);
  call(g, t);
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "read_shell", input: {} }, t), undefined);
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "read", input: {} }, t), undefined);
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "board_post", input: {} }, t), undefined);
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "write", input: {} }, t).block, true);
});

test("no block after task review", () => {
  const g = gate();
  const t = task();
  call(g, t);
  call(g, t);
  const reviewing = task({ status: "review" });
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, reviewing), undefined);
});

test("two sessions isolated", () => {
  const g = gate();
  const ta = task({ id: "t-a" });
  const tb = task({ id: "t-b" });
  call(g, ta);
  call(g, ta);
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, ta).block, true);
  assert.equal(g.beforeTool({ sessionID: "ses_b", tool: "edit", input: {} }, tb), undefined);
});

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("nudge fires on the time threshold", async () => {
  const g = gate({ cadence_every_calls: 0, cadence_every_ms: 20 });
  const t = task({ started_at: Date.now(), created_at: Date.now() - 1000, last_post_at: 0 });
  assert.equal(call(g, t), false);
  await sleep(40);
  assert.equal(call(g, t), true);
});

test("block fires on the time threshold", async () => {
  const g = gate({ cadence_every_calls: 0, cadence_block_calls: 0, cadence_block_ms: 20 });
  const t = task({ started_at: Date.now(), created_at: Date.now() - 1000, last_post_at: 0 });
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, t), undefined);
  await sleep(40);
  assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, t).block, true);
});

test("namespaced board_post resets the count", () => {
  for (const name of ["board.board_post", "mcp__board__board_post"]) {
    const g = gate();
    const t = task();
    call(g, t);
    call(g, t);
    assert.equal(g._state.get("ses_a").calls, 2);
    g.afterTool({ sessionID: "ses_a", tool: name, status: "completed" }, t);
    assert.equal(g._state.get("ses_a").calls, 0);
    assert.equal(g._state.get("ses_a").blocked, false);
  }
});

test("namespaced board_verdict resets the count and lifts the block", () => {
  for (const name of ["board.board_verdict", "mcp__board__board_verdict"]) {
    const g = gate();
    const t = task();
    call(g, t);
    call(g, t);
    assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, t).block, true);
    g.afterTool({ sessionID: "ses_a", tool: name, status: "completed" }, t);
    assert.equal(g._state.get("ses_a").calls, 0);
    assert.equal(g.beforeTool({ sessionID: "ses_a", tool: "edit", input: {} }, t), undefined);
  }
});

test("namespaced board tools do not count", () => {
  const g = gate();
  const t = task();
  call(g, t, "mcp__board__board_post");
  call(g, t, "board.board_read");
  assert.equal(g._state.get("ses_a").calls, 0);
});

test("namespaced mutating tools are denied while blocked", () => {
  for (const name of ["mcp__fs__write", "board.edit", "task.subagent", "shell"]) {
    const g = gate();
    const t = task();
    call(g, t);
    call(g, t);
    assert.equal(g.beforeTool({ sessionID: "ses_a", tool: name, input: {} }, t).block, true, name);
  }
  for (const name of ["mcp__board__board_post", "board.read", "read_shell"]) {
    const g = gate();
    const t = task();
    call(g, t);
    call(g, t);
    assert.equal(g.beforeTool({ sessionID: "ses_a", tool: name, input: {} }, t), undefined, name);
  }
});
