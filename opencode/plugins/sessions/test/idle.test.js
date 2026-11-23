import test from "node:test";
import assert from "node:assert/strict";
import { createIdleWatch } from "../lib/idle.js";

const clock = (start = 1_000) => {
  let t = start;
  return { now: () => t, tick: (ms) => { t += ms; } };
};

test("watch rejects a missing target and a self-watch", () => {
  const watch = createIdleWatch({ notify() {} });
  assert.equal(watch.watch("", "caller"), false);
  assert.equal(watch.watch("same", "same"), false);
  assert.equal(watch.size(), 0);
  assert.equal(watch.watch("target", "caller", "Title"), true);
  assert.equal(watch.size(), 1);
});

test("watch rejects an empty caller", () => {
  const watch = createIdleWatch({ notify() {} });
  assert.equal(watch.watch("ses_target", ""), false);
  assert.equal(watch.size(), 0);
});

test("unwatch removes one entry", () => {
  const watch = createIdleWatch({ notify() {} });
  watch.watch("a", "c1");
  watch.watch("b", "c1");
  watch.unwatch("a");
  assert.equal(watch.size(), 1);
});

test("session.idle consumes the entry and notifies once", async () => {
  const calls = [];
  const watch = createIdleWatch({ notify: async (...args) => calls.push(args) });
  watch.watch("t1", "caller", "Label");

  assert.equal(await watch.ingest({ type: "session.idle", sessionID: "t1" }), true);
  assert.equal(watch.size(), 0);
  assert.deepEqual(calls.map((c) => [c[0], c[1].callerID, c[1].label]), [["t1", "caller", "Label"]]);

  // Second idle for the same session is not a watch hit.
  assert.equal(await watch.ingest({ type: "session.idle", sessionID: "t1" }), false);
  assert.equal(calls.length, 1);
});

test("non-idle events and unknown sessions are ignored", async () => {
  const calls = [];
  const watch = createIdleWatch({ notify: async (...a) => calls.push(a) });
  watch.watch("t1", "caller");
  assert.equal(await watch.ingest({ type: "session.updated", sessionID: "t1" }), false);
  assert.equal(await watch.ingest({ type: "session.idle", sessionID: "other" }), false);
  assert.equal(watch.size(), 1);
  assert.equal(calls.length, 0);
});

test("ingest reads the type and id from properties and nested session", async () => {
  const seen = [];
  const watch = createIdleWatch({ notify: async (id, entry) => seen.push([id, entry.callerID]) });
  watch.watch("p1", "caller");
  assert.equal(await watch.ingest({ properties: { type: "session.idle", sessionID: "p1" } }), true);
  watch.watch("n1", "caller");
  assert.equal(await watch.ingest({ type: "session.idle", session: { id: "n1" } }), true);
  assert.deepEqual(seen, [["p1", "caller"], ["n1", "caller"]]);
});

test("prune drops entries older than ttl", async () => {
  const c = clock();
  const calls = [];
  const watch = createIdleWatch({ notify: async (...a) => calls.push(a), ttlMs: 100, now: c.now });
  watch.watch("old", "caller");
  c.tick(101);
  watch.watch("fresh", "caller");
  watch.prune();
  assert.equal(watch.size(), 1);
  assert.equal(await watch.ingest({ type: "session.idle", sessionID: "old" }), false);
  assert.equal(await watch.ingest({ type: "session.idle", sessionID: "fresh" }), true);
  assert.equal(calls.length, 1);
});

const fakeTimers = () => {
  let id = 0;
  const timers = new Map();
  return {
    setTimer(fn, ms) { const h = ++id; timers.set(h, { fn, ms }); return h; },
    clearTimer(h) { timers.delete(h); },
    get size() { return timers.size; },
    async run() { for (const { fn } of [...timers.values()]) await fn(); },
  };
};

test("watch starts one shared poll timer and a second watch adds none", () => {
  const t = fakeTimers();
  const watch = createIdleWatch({
    notify() {}, check: async () => false, setTimer: t.setTimer, clearTimer: t.clearTimer,
  });
  assert.equal(t.size, 0);
  watch.watch("a", "caller");
  assert.equal(t.size, 1);
  watch.watch("b", "caller");
  assert.equal(t.size, 1);
});

test("no check means no poll timer", () => {
  const t = fakeTimers();
  const watch = createIdleWatch({ notify() {}, setTimer: t.setTimer, clearTimer: t.clearTimer });
  watch.watch("a", "caller");
  assert.equal(t.size, 0);
});

test("poll tick notifies once, deletes the entry and stops the timer when empty", async () => {
  const calls = [];
  const t = fakeTimers();
  const watch = createIdleWatch({
    notify: async (id, entry) => calls.push([id, entry.callerID]),
    check: async () => true,
    setTimer: t.setTimer,
    clearTimer: t.clearTimer,
  });
  watch.watch("x", "caller", "T");
  assert.equal(t.size, 1);
  await t.run();
  assert.deepEqual(calls, [["x", "caller"]]);
  assert.equal(watch.size(), 0);
  assert.equal(t.size, 0);
});

test("event ingest and poll never double-notify", async () => {
  const calls = [];
  const t = fakeTimers();
  const watch = createIdleWatch({
    notify: async (id) => calls.push(id),
    check: async () => true,
    setTimer: t.setTimer,
    clearTimer: t.clearTimer,
  });
  watch.watch("d", "caller");
  assert.equal(await watch.ingest({ type: "session.idle", sessionID: "d" }), true);
  await t.run();
  assert.deepEqual(calls, ["d"]);
  assert.equal(t.size, 0);
});

test("stop clears the poll timer and keeps entries", () => {
  const t = fakeTimers();
  const watch = createIdleWatch({
    notify() {}, check: async () => false, setTimer: t.setTimer, clearTimer: t.clearTimer,
  });
  watch.watch("s", "caller");
  assert.equal(t.size, 1);
  watch.stop();
  assert.equal(t.size, 0);
  assert.equal(watch.size(), 1);
});