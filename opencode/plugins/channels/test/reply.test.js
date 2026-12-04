// reply_to must resolve against the channel jsonl itself (tail scan), not a
// paginated cache: a recent id past the old 200-message read cap still works,
// while unknown ids and ids from another channel still error.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { createStore } from "../src/store.js";
import { registerTools } from "../src/tools.js";

async function harness() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "channels-reply-"));
  const store = createStore({ dir });
  await store.init();
  const tools = new Map();
  registerTools(
    { add: (t) => tools.set(t.name, t) },
    { store, config: { rate_limit_per_min: 0, rate_limit_burst: 0 } },
  );
  async function call(name, args, sessionID = "ses_a") {
    const res = await tools.get(name).execute(args || {}, { sessionID, agent: "Worker" });
    return JSON.parse(res.content);
  }
  return { dir, store, tools, call };
}

test("reply_to resolves a recent message by id and stores it", async () => {
  const h = await harness();
  const created = await h.call("channel_create", { name: "room" }, "ses_a");
  const id = created.id;

  // Push the target past the old 200-message read window (tail scan is 500).
  for (let i = 0; i < 205; i++) {
    const p = await h.call("channel_post", { channel_id: id, text: `m${i}` }, "ses_a");
    assert.equal(p.ok, true);
  }
  const page = await h.store.read(id, { since: 200, limit: 200 });
  const target = page.messages[page.messages.length - 1];
  assert.ok(target.seq > 200, "target sits past the old 200-message read cap");

  const reply = await h.call("channel_post", { channel_id: id, text: "reply", reply_to: target.id }, "ses_a");
  assert.equal(reply.ok, true);

  const rows = (await h.store.read(id, { since: 200, limit: 200 })).messages;
  const stored = rows.find((m) => m.id === reply.id);
  assert.equal(stored.reply_to, target.id);
  assert.equal(stored.reply_to_seq, target.seq);
});

test("reply_to rejects an unknown id", async () => {
  const h = await harness();
  const created = await h.call("channel_create", { name: "room" }, "ses_a");
  const res = await h.call(
    "channel_post",
    { channel_id: created.id, text: "reply", reply_to: "cm-999-000000" },
    "ses_a",
  );
  assert.equal(res.ok, false);
  assert.equal(res.error, "reply_to 'cm-999-000000' not found in this channel.");
});

test("reply_to rejects a message id from another channel", async () => {
  const h = await harness();
  const a = await h.call("channel_create", { name: "a" }, "ses_a");
  const b = await h.call("channel_create", { name: "b" }, "ses_a");
  const posted = await h.call("channel_post", { channel_id: a.id, text: "in a" }, "ses_a");
  assert.equal(posted.ok, true);

  const res = await h.call(
    "channel_post",
    { channel_id: b.id, text: "cross", reply_to: posted.id },
    "ses_a",
  );
  assert.equal(res.ok, false);
  assert.equal(res.error, `reply_to '${posted.id}' not found in this channel.`);
});
