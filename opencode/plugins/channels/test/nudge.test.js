import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { createStore } from "../src/store.js";
import { createNudge } from "../src/nudge.js";
import { startOutbox } from "../src/outbox.js";

const AFTER = 600000;

async function setup({ wakeSynthetic } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "channels-nudge-"));
  let clock = 1_000_000;
  const store = createStore({ dir, now: () => clock });
  await store.init();
  const ch = await store.create({ name: "room", created_by: "ses_a", label: "alice" });
  await store.join(ch.id, { member_id: "ses_b", label: "bob" });
  const calls = [];
  const logs = [];
  let readCalls = 0;
  const realRead = store.read.bind(store);
  store.read = (...args) => {
    readCalls++;
    return realRead(...args);
  };
  const fn = wakeSynthetic || (async (ids, text) => calls.push({ ids, text }));
  const nudge = createNudge({
    store,
    wakeSynthetic: fn,
    log: (line) => logs.push(line),
    now: () => clock,
    afterMs: AFTER,
  });
  return {
    store,
    ch,
    nudge,
    calls,
    logs,
    getReadCalls: () => readCalls,
    setClock: (v) => (clock = v),
  };
}

test("stale mention fires one synthetic nudge and records last_nudge_seq", async () => {
  const t = await setup();
  await t.store.post(t.ch.id, { from: "ses_a", mentions: ["ses_b"], text: "@bob hi" });
  t.setClock(1_000_000 + AFTER);
  await t.nudge.tick();

  // nudge routes through wakeSynthetic (fake), never the plain wake/prompt path
  assert.equal(t.calls.length, 1);
  assert.deepEqual(t.calls[0].ids, ["ses_b"]);
  assert.equal(
    t.calls[0].text,
    "[channels] mention from alice in #room is still unread after 10 min. channel_read.",
  );
  assert.equal((await t.store.get(t.ch.id)).members.ses_b.last_nudge_seq, 1);
});

test("second tick does nothing", async () => {
  const t = await setup();
  await t.store.post(t.ch.id, { from: "ses_a", mentions: ["ses_b"], text: "hi" });
  t.setClock(1_000_000 + AFTER);
  await t.nudge.tick();
  await t.nudge.tick();
  assert.equal(t.calls.length, 1);
});

test("minIntervalMs suppresses an immediate tick and allows one after the interval", async () => {
  const t = await setup();
  await t.store.post(t.ch.id, { from: "ses_a", mentions: ["ses_b"], text: "hi" });
  t.setClock(1_000_000 + AFTER);
  await t.nudge.tick();
  const readsAfterFirst = t.getReadCalls();
  const callsAfterFirst = t.calls.length;
  assert.ok(readsAfterFirst > 0, "first tick should read");

  await t.nudge.tick();
  assert.equal(t.getReadCalls(), readsAfterFirst, "immediate tick must not read");
  assert.equal(t.calls.length, callsAfterFirst, "immediate tick must not nudge");

  t.setClock(1_000_000 + AFTER + 30000);
  await t.nudge.tick();
  assert.ok(t.getReadCalls() > readsAfterFirst, "tick after the interval should read");
});

test("message younger than afterMs is ignored", async () => {
  const t = await setup();
  t.setClock(1_000_000 + 300_000);
  await t.store.post(t.ch.id, { from: "ses_a", mentions: ["ses_b"], text: "fresh" });
  await t.nudge.tick();
  assert.equal(t.calls.length, 0);
});

test("mention of a non-member is ignored", async () => {
  const t = await setup();
  await t.store.post(t.ch.id, { from: "ses_a", mentions: ["ses_zzz"], text: "@zzz hi" });
  t.setClock(1_000_000 + AFTER);
  await t.nudge.tick();
  assert.equal(t.calls.length, 0);
});

test("wake failure is logged, not thrown, and still marks the nudge", async () => {
  const t = await setup({
    wakeSynthetic: async () => {
      throw new Error("boom");
    },
  });
  await t.store.post(t.ch.id, { from: "ses_a", mentions: ["ses_b"], text: "hi" });
  t.setClock(1_000_000 + AFTER);
  await t.nudge.tick();
  assert.equal(t.logs.length, 1);
  assert.match(t.logs[0], /nudge wake failed boom/);
  assert.equal((await t.store.get(t.ch.id)).members.ses_b.last_nudge_seq, 1);
});

test("outbox tick drains, then runs nudge and logs its failure", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "channels-nudge-outbox-"));
  const logs = [];
  let ticks = 0;
  const outbox = startOutbox({
    store: null,
    dir,
    intervalMs: 0,
    log: (line) => logs.push(line),
    nudge: {
      async tick() {
        ticks++;
        throw new Error("x");
      },
    },
  });
  await outbox.tick();
  outbox.stop();
  assert.equal(ticks, 1);
  assert.ok(logs.some((line) => /outbox: nudge failed x/.test(line)), logs.join("|"));
});

test("markNudge returns the stored number and never regresses", async () => {
  const t = await setup();
  assert.equal(await t.store.markNudge(t.ch.id, "ses_b", 3), 3);
  assert.equal(await t.store.markNudge(t.ch.id, "ses_b", 1), 3);
  const members = (await t.store.list())[0].members;
  assert.equal(members.ses_b.last_nudge_seq, 3);
});
