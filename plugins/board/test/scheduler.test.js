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


function nudgeFixture({ list = [], bind = {}, config = { pending_nudge_ms: 60_000 }, start = 1_000_000 } = {}) {
  let clock = start;
  const wakes = [];
  const order = [];
  const rows = [...list];
  let listCalls = 0;
  const scheduler = createScheduler({
    tasks: {
      promoteReady: async () => order.push("promote"),
      list: () => {
        listCalls += 1;
        return rows;
      },
    },
    liveness: { tick: async () => order.push("liveness") },
    roots: () => ["root1"],
    store: { readBind: () => bind },
    wake: async (target, text) => {
      order.push("wake:" + target);
      wakes.push({ target, text });
    },
    config,
    now: () => clock,
  });
  return {
    scheduler,
    rows,
    wakes,
    order,
    listCalls: () => listCalls,
    advance: (ms) => {
      clock += ms;
    },
  };
}

test("pending nudge is off by default: no wake and no task read", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", dispatched_by: "ses_a" }],
    config: {},
  });

  await t.scheduler.tick();
  t.advance(10_000_000);
  await t.scheduler.tick();

  assert.deepEqual(t.wakes, []);
  assert.equal(t.listCalls(), 0, "default config must not list tasks for the nudge");
  assert.deepEqual(t.order, ["promote", "liveness", "promote", "liveness"]);
});

test("opt-in pending_nudge_ms 60000 wakes once per interval per target", async () => {
  const t = nudgeFixture({
    list: [
      { id: "a", status: "ready", dispatched_by: "ses_a" },
      { id: "b", status: "review", dispatched_by: "ses_b" },
    ],
    config: { pending_nudge_ms: 60_000 },
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target), ["ses_a", "ses_b"]);

  t.advance(59_999);
  await t.scheduler.tick();
  assert.equal(t.wakes.length, 2, "inside the interval: no repeat");

  t.advance(1);
  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target), ["ses_a", "ses_b", "ses_a", "ses_b"]);
});

test("pending nudge runs after liveness and covers ready+review", async () => {
  const t = nudgeFixture({
    config: { pending_nudge_ms: 120_000 },
    list: [
      { id: "a", status: "ready", dispatched_by: "ses_a" },
      { id: "b", status: "review", dispatched_by: "ses_b" },
      { id: "c", status: "done", dispatched_by: "ses_c" },
    ],
  });

  assert.equal(await t.scheduler.tick(), true);
  assert.deepEqual(t.order, ["promote", "liveness", "wake:ses_a", "wake:ses_b"]);
  assert.equal(t.wakes[0].text, "[board] PENDING: 1 ready, 1 review. Claim or post a verdict.");

  t.advance(60_000);
  await t.scheduler.tick();
  assert.equal(t.wakes.length, 2, "inside pending_nudge_ms: no repeat");

  t.advance(60_000);
  await t.scheduler.tick();
  assert.equal(t.wakes.length, 4, "interval elapsed: nudged again");
});

test("pending nudge de-duplicates targets", async () => {
  const t = nudgeFixture({
    list: [
      { id: "a", status: "ready", dispatched_by: "ses_same" },
      { id: "b", status: "review", dispatched_by: "ses_same" },
    ],
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target), ["ses_same"]);
  assert.equal(t.wakes[0].text, "[board] PENDING: 1 ready, 1 review. Claim or post a verdict.");
});

test("pending nudge clears state when nothing is pending", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", dispatched_by: "ses_a" }],
  });

  await t.scheduler.tick();
  assert.equal(t.wakes.length, 1);

  t.rows.length = 0;
  await t.scheduler.tick();
  assert.equal(t.wakes.length, 1);

  t.rows.push({ id: "b", status: "review", dispatched_by: "ses_a" });
  await t.scheduler.tick();
  assert.equal(t.wakes.length, 2, "cleared state nudges immediately");
});

test("pending nudge with no owner wakes nobody", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready" }],
    bind: { ses_bound: "root1", ses_wrapped: { root: "root1" }, ses_other: "root2" },
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes, []);
});

test("pending nudge never wakes the root string", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "review", created_by: "swarm-build" }],
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes, []);
});

test("a dispatched_by task suppresses the bind fallback", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", dispatched_by: "ses_owner" }],
    bind: { ses_bound: "root1" },
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target), ["ses_owner"]);
});

test("a ready task with created_by wakes only that session", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", created_by: "ses_creator" }],
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target), ["ses_creator"]);
});

test("a review task with dispatched_by wakes only that session", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "review", created_by: "ses_creator", dispatched_by: "ses_dispatcher" }],
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target), ["ses_dispatcher"]);
});

test("three tasks with three owners produce three wakes, not a bind-wide wake", async () => {
  const bind = {};
  for (let i = 0; i < 20; i += 1) bind[`ses_hist${i}`] = "root1";
  const t = nudgeFixture({
    list: [
      { id: "a", status: "ready", created_by: "ses_a" },
      { id: "b", status: "ready", dispatched_by: "ses_b" },
      { id: "c", status: "review", created_by: "ses_c" },
    ],
    bind,
  });

  await t.scheduler.tick();
  assert.deepEqual(t.wakes.map((w) => w.target).sort(), ["ses_a", "ses_b", "ses_c"]);
  assert.equal(t.wakes.length, 3);
});

test("pending nudge escalates past pending_nudge_max and keeps going", async () => {
  const t = nudgeFixture({
    list: [{ id: "a", status: "ready", dispatched_by: "ses_a" }],
    config: { pending_nudge_ms: 1000, pending_nudge_max: 2 },
  });

  await t.scheduler.tick();
  assert.doesNotMatch(t.wakes[0].text, /Escalated/);

  t.advance(1000);
  await t.scheduler.tick();
  assert.doesNotMatch(t.wakes[1].text, /Escalated/);

  t.advance(1000);
  await t.scheduler.tick();
  assert.match(t.wakes[2].text, /Escalated 3\.$/);

  t.advance(1000);
  await t.scheduler.tick();
  assert.match(t.wakes[3].text, /Escalated 4\.$/);
});
