import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

import { createScheduler } from "../src/scheduler.js";
import { createLiveness } from "../src/liveness/index.js";
import { renderNudge } from "../src/digest.js";

test("tick promotes every root, then ticks liveness once", async () => {
  const promoted = [];
  const events = [];
  const scheduler = createScheduler({
    tasks: { promoteReady: async (root) => promoted.push(root) },
    liveness: { tick: async () => events.push("liveness") },
    roots: () => ["r1", "r2"],
  });

  assert.equal(await scheduler.tick(), true);
  assert.deepEqual(promoted, ["r1", "r2"]);
  assert.deepEqual(events, ["liveness"]);
});

test("tick tolerates missing promoteReady", async () => {
  let ticks = 0;
  const scheduler = createScheduler({
    tasks: {},
    liveness: { tick: async () => ticks++ },
    roots: () => ["r1"],
  });
  assert.equal(await scheduler.tick(), true);
  assert.equal(ticks, 1);
});

test("tick does not overlap", async () => {
  let release;
  const gate = new Promise((resolve) => (release = resolve));
  const promoted = [];
  let livenessTicks = 0;
  const scheduler = createScheduler({
    tasks: {
      promoteReady: async (root) => {
        promoted.push(root);
        await gate;
      },
    },
    liveness: {
      tick: async () => {
        livenessTicks += 1;
      },
    },
    roots: () => ["r1"],
  });

  const first = scheduler.tick();
  const second = scheduler.tick();
  assert.equal(await second, false);
  assert.deepEqual(promoted, ["r1"]);
  assert.equal(livenessTicks, 0);

  release();
  assert.equal(await first, true);
  assert.equal(livenessTicks, 1);
});

test("start/stop are idempotent and the interval is unref'd", () => {
  const realSet = globalThis.setInterval;
  const realClear = globalThis.clearInterval;
  let created = 0;
  let cleared = 0;
  let unrefs = 0;
  const handle = { unref: () => unrefs++ };
  globalThis.setInterval = () => {
    created += 1;
    return handle;
  };
  globalThis.clearInterval = () => cleared++;

  try {
    const scheduler = createScheduler({ tasks: {}, liveness: {}, roots: () => [] });
    scheduler.start();
    scheduler.start();
    assert.equal(created, 1);
    assert.equal(unrefs, 1);

    scheduler.stop();
    scheduler.stop();
    assert.equal(cleared, 1);

    scheduler.start();
    assert.equal(created, 2);
    scheduler.stop();
    assert.equal(cleared, 2);
  } finally {
    globalThis.setInterval = realSet;
    globalThis.clearInterval = realClear;
  }
});

test("AWAIT_VERDICT fires once per epoch for a review task", async () => {
  let clock = 1_000_000;
  const woken = [];
  const task = { id: "t1", status: "review", last_post_at: clock - 10_000, session_id: "ses1" };
  const liveness = createLiveness({
    tasks: {
      get: async () => task,
      list: async () => [task],
      transition: async () => task,
    },
    config: {
      root: "root1",
      await_verdict_ms: 5_000,
      nudge_after_ms: 0,
      nudge_interval_ms: 0,
      max_nudges: 5,
    },
    wake: async (_target, text) => woken.push(text),
    now: () => clock,
  });

  liveness.seed("ses1", { taskId: "t1", lastPostAt: task.last_post_at, status: "review" });

  await liveness.tick();
  assert.equal(woken.length, 1);
  assert.match(woken[0], /AWAIT_VERDICT/);

  // Same epoch: the flag must not fire again.
  await liveness.tick();
  assert.equal(woken.length, 1);

  // A new event opens a fresh epoch, so it may fire again.
  liveness.ingest({ type: "session.step.started", properties: { sessionID: "ses1", taskID: "t1" } });
  clock += 1_000;
  await liveness.tick();
  assert.equal(woken.length, 2);
});

test("digest renders the AWAIT_VERDICT line", () => {
  assert.match(renderNudge("AWAIT_VERDICT", { taskId: "t1" }), /board_verdict/);
});

// A lane that attached during the subagent call must not be reset to
// unattached by the execute.after seed.
test("execute.after seed does not reset attached to false", async () => {
  const source = fs.readFileSync(new URL("../src/index.js", import.meta.url), "utf8");
  const at = source.indexOf("liveness.seed(bound.sessionId");
  assert.ok(at >= 0, "execute.after seed call not found");
  const block = source.slice(at, source.indexOf("});", at));
  assert.doesNotMatch(block, /attached\s*:/);
});

// V2 session.idle carries the id at event.data.sessionID; the subscription used
// to ignore event.data, so idle transitions never ran.
test("event subscription extracts data.sessionID before onSessionIdle", () => {
  const source = fs.readFileSync(new URL("../src/index.js", import.meta.url), "utf8");
  const idleAt = source.indexOf("liveness.onSessionIdle(sessionID)");
  assert.ok(idleAt >= 0, "onSessionIdle call not found");
  const before = source.slice(0, idleAt);
  const assignAt = before.lastIndexOf("const sessionID = String(");
  assert.ok(assignAt >= 0, "sessionID assignment not found before onSessionIdle");
  const block = before.slice(assignAt);
  for (const field of ["data.sessionID", "data.sessionId", "data.session_id"]) {
    assert.ok(block.includes(field), `sessionID extraction missing ${field}`);
  }
});

test("seed without attached keeps a prior attach", () => {
  const liveness = createLiveness({ store: {}, tasks: {}, config: { root: "root1" } });
  liveness.seed("ses1", { taskId: "t1", attached: true });
  liveness.seed("ses1", { taskId: "t1", status: "running" });
  assert.equal(liveness.snapshot("ses1").attached, true);
});

async function idleFixture({ status = "running", attached = false, messages = [], now } = {}) {
  const transitions = [];
  const task = { id: "t1", status, attached, session_id: "ses1" };
  const liveness = createLiveness({
    store: { readBoard: async () => ({ messages }) },
    tasks: { get: async () => task, list: async () => [task], transition: async (...args) => transitions.push(args) },
    config: { root: "root1" },
    now,
  });
  liveness.seed("ses1", { taskId: "t1", attached, status });
  return { liveness, transitions };
}

test("onSessionIdle moves a running attached task to review with no messages", async () => {
  let t = 0;
  const { liveness, transitions } = await idleFixture({ attached: true, messages: [], now: () => t });
  // The seed starts the quiet clock; a fresh lane must be quiet for 10s first.
  t = 11_000;
  // Attach lives on the lane record; the task record itself is not attached.
  const result = await liveness.onSessionIdle("ses1");
  assert.equal(result && result.kind, "IDLE");
  assert.equal(transitions.length, 1);
  assert.equal(transitions[0][2], "review");
  assert.equal(liveness.snapshot("ses1").status, "review");
});

test("onSessionIdle leaves a running unattached task alone with no messages", async () => {
  const { liveness, transitions } = await idleFixture({ attached: false, messages: [] });
  const result = await liveness.onSessionIdle("ses1");
  assert.equal(result && result.kind, "IDLE");
  assert.deepEqual(transitions, []);
  assert.equal(liveness.snapshot("ses1").status, "running");
});

test("onSessionIdle still moves a RESULT post to review", async () => {
  const messages = [
    { seq: 1, task_id: "t1", from: "ses1", body: "[t1;wt-t1] RESULT: done", ts: 1000 },
  ];
  const { liveness, transitions } = await idleFixture({ attached: true, messages });
  const result = await liveness.onSessionIdle("ses1");
  assert.equal(result.kind, "RESULT");
  assert.equal(transitions[0][2], "review");
  assert.equal(liveness.snapshot("ses1").status, "review");
});


function nudgeFixture({ list = [], config = { pending_nudge_ms: 60_000 }, start = 1_000_000 } = {}) {
  let clock = start;
  const wakes = [];
  let listCalls = 0;
  const scheduler = createScheduler({
    tasks: {
      promoteReady: async () => {},
      list: async () => {
        listCalls += 1;
        return list;
      },
    },
    liveness: { tick: async () => {} },
    roots: () => ["root1"],
    wake: async (target, text) => wakes.push({ target, text }),
    config,
    now: () => clock,
  });
  return {
    scheduler,
    wakes,
    advance: (ms) => {
      clock += ms;
    },
    listCalls: () => listCalls,
  };
}

test("pendingNudge never wakes, even long after the interval", async () => {
  const t = nudgeFixture({
    list: [
      { id: "a", status: "ready", dispatched_by: "ses_a", updated_at: 1_000_000 - 600_000 },
      { id: "b", status: "review", dispatched_by: "ses_b", last_post_at: 1_000_000 - 600_000 },
    ],
    config: { pending_nudge_ms: 60_000 },
  });

  await t.scheduler.tick();
  t.advance(10_000_000);
  await t.scheduler.tick();

  assert.deepEqual(t.wakes, [], "the scheduler must never call wake for pending tasks");
  assert.equal(t.listCalls(), 0, "the tick no longer lists tasks");
});

test("pendingSummary counts ready+review older than the interval", async () => {
  const t = nudgeFixture({
    list: [
      { id: "a", status: "ready", updated_at: 1_000_000 - 60_000 },
      { id: "b", status: "review", last_post_at: 1_000_000 - 120_000 },
      { id: "fresh", status: "ready", updated_at: 1_000_000 - 59_999 },
      { id: "done", status: "done", updated_at: 1_000_000 - 600_000 },
    ],
    config: { pending_nudge_ms: 60_000 },
  });

  const result = await t.scheduler.pendingSummary("root1");
  assert.equal(result.count, 2);
  assert.equal(result.text, "[board] 2 pending task(s); post a verdict or resume them.");
});

test("pendingSummary accepts { root } and is empty at count 0", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", updated_at: 999_999 }],
    config: { pending_nudge_ms: 60_000 },
  });

  const result = await t.scheduler.pendingSummary({ root: "root1" });
  assert.deepEqual(result, { count: 0, text: "" });
});

test("pendingSummary is off when pending_nudge_ms is 0 and does not list", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", updated_at: 0 }],
    config: {},
  });

  const result = await t.scheduler.pendingSummary("root1");
  assert.deepEqual(result, { count: 0, text: "" });
  assert.equal(t.listCalls(), 0, "disabled config must not read tasks");
});

test("pendingSummary is empty without a root or tasks", async () => {
  const scheduler = createScheduler({ tasks: {}, config: { pending_nudge_ms: 60_000 } });
  assert.deepEqual(await scheduler.pendingSummary(null), { count: 0, text: "" });
});
