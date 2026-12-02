// End-to-end wiring test: real createStore + createWake + registerTools +
// startOutbox against a temp CHANNELS_DIR. Covers create -> join -> mention
// wake -> unread -> read -> outbox-once, plus the @opencode/plugin isolation.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { createStore } from "../src/store.js";
import { registerTools } from "../src/tools.js";
import { createWake } from "../src/wake.js";
import { startOutbox } from "../src/outbox.js";

async function harness({ floor = 0 } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "channels-e2e-"));
  const store = createStore({ dir });
  await store.init();
  const wakes = [];
  const ctx = { session: { async synthetic(o) { wakes.push(o); } } };
  const { wake } = createWake({
    ctx,
    floorMs: floor,
    now: () => Date.now(),
    logPath: path.join(dir, "wake.log"),
    statePath: path.join(dir, "wake-state.json"),
  });
  const tools = new Map();
  const order = [];
  registerTools(
    { add: (t) => (order.push(t.name), tools.set(t.name, t)) },
    { store, wake, config: { rate_limit_per_min: 0, rate_limit_burst: 0 } },
  );
  async function call(name, args, sessionID = "ses_a") {
    const tool = tools.get(name);
    assert.ok(tool, `${name} is registered`);
    const res = await tool.execute(args || {}, { sessionID, agent: "Worker" });
    return JSON.parse(res.content);
  }
  return { dir, store, wakes, ctx, tools, order, call };
}

test("end-to-end: create, join, mention wake, unread, read, outbox once", async () => {
  const h = await harness();

  const created = await h.call("channel_create", { name: "standup" }, "ses_owner");
  const id = created.id;
  assert.match(id, /^ch-[0-9a-f]{8}$/);

  // Probe joins at the current tail (no backlog).
  const join = await h.call("channel_join", { channel_id: id, label: "probe" }, "ses_probe");
  assert.equal(join.ok, true);
  assert.equal(join.last_read_seq, 0);

  // Owner posts with a mention of the probe -> exactly one synthetic wake.
  const post = await h.call("channel_post", { channel_id: id, text: "ping", mentions: ["ses_probe"] }, "ses_owner");
  assert.equal(post.ok, true);
  assert.equal(post.seq, 1);
  assert.deepEqual(post.woke, ["ses_probe"]);
  assert.equal(h.wakes.length, 1);
  assert.equal(h.wakes[0].sessionID, "ses_probe");
  assert.equal(h.wakes[0].text, "[channels] 1 unread: #standup(1). Use channel_read.");

  // unread = seq - last_read_seq.
  const list = await h.call("channel_list", {}, "ses_probe");
  assert.equal(list.channels[0].unread, 1);
  assert.equal(list.channels[0].last_read_seq, 0);

  // read advances the cursor and returns the text.
  const read = await h.call("channel_read", { channel_id: id }, "ses_probe");
  assert.equal(read.messages.length, 1);
  assert.equal(read.messages[0].text, "ping");
  assert.equal(read.last_read_seq, 1);
  assert.equal(read.unread, 0);
  const after = await h.call("channel_list", {}, "ses_probe");
  assert.equal(after.channels[0].unread, 0);

  // Outbox: a "user" record posts once; a second tick is a no-op.
  await h.call("channel_invite", { channel_id: id, member_id: "user" }, "ses_owner");
  const outboxDir = path.join(h.dir, "outbox");
  fs.mkdirSync(outboxDir, { recursive: true });
  const outbox = startOutbox({ store: h.store, dir: outboxDir, intervalMs: 0 });
  const file = path.join(outboxDir, "g1.json");
  fs.writeFileSync(file, JSON.stringify({ key: "g1", channel_id: id, from: "user", text: "from gui" }));

  const before = h.store.readMessages(id).length;
  await outbox.tick();
  await outbox.tick();
  outbox.stop();

  const rows = h.store.readMessages(id);
  assert.equal(rows.length, before + 1, "outbox posts exactly once");
  assert.equal(rows.at(-1).from, "user");
  assert.equal(rows.at(-1).text, "from gui");
  assert.equal(fs.existsSync(file), false);
});

test("only src/index.js imports @opencode/plugin", () => {
  const src = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
  for (const name of fs.readdirSync(src).filter((f) => f.endsWith(".js"))) {
    const text = fs.readFileSync(path.join(src, name), "utf8");
    if (name === "index.js") assert.match(text, /@opencode\/plugin/);
    else assert.doesNotMatch(text, /@opencode\/plugin/, `${name} must stay plain Node`);
  }
});
