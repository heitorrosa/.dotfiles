// Passive "new message" nudge: every other session seat gets one prompt/steer
// wake (so an idle agent starts a turn, no reply required), except the author
// and members the message already mentions. Fake store and fake wake with the
// same 60 s floor; no real files or sessions.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { startOutbox } from "../src/outbox.js";
import { registerTools, nudgeTargets } from "../src/tools.js";

function makeStore() {
  const channels = {
    ch_1: {
      id: "ch_1",
      name: "general",
      archived: false,
      seq: 0,
      members: {
        user: { member_id: "user", label: "user", kind: "user", last_read_seq: 0 },
        ses_a: { member_id: "ses_a", label: "alice", kind: "session", last_read_seq: 0 },
        ses_b: { member_id: "ses_b", label: "bob", kind: "session", last_read_seq: 0 },
        ses_c: { member_id: "ses_c", label: "carol", kind: "session", last_read_seq: 0 },
        bot_x: { member_id: "bot_x", label: "bot", kind: "session", last_read_seq: 0 },
      },
    },
  };
  const posts = [];
  const reads = [];
  return {
    posts,
    reads,
    async get(id) {
      const ch = channels[id];
      if (!ch) {
        const err = new Error(`no channel '${id}'`);
        err.code = "no_channel";
        throw err;
      }
      return ch;
    },
    async list(memberId) {
      return Object.values(channels).filter((ch) => ch.members[memberId]);
    },
    async markRead(id, memberId, seq) {
      const ch = channels[id];
      const seat = ch.members[memberId];
      if (seat) seat.last_read_seq = Math.max(Number(seat.last_read_seq) || 0, Number(seq) || 0);
      reads.push({ id, memberId, seq });
      return seat && seat.last_read_seq;
    },
    async post(id, rec) {
      const ch = channels[id];
      ch.seq += 1;
      const msg = { id: `cm-${ch.seq}`, channel_id: id, seq: ch.seq, ...rec };
      posts.push(msg);
      return msg;
    },
  };
}

// Fake wake: the plain prompt path carries the real 60 s floor, so the same
// target woken twice inside a minute is floored rather than queued. synthetic
// stays available but a nudge must never reach it.
function fakeWake({ floorMs = 60000 } = {}) {
  let clock = 1000;
  const last = new Map();
  const delivered = [];
  const floors = [];
  const syntheticCalls = [];
  async function wake(targets, text) {
    const out = [];
    for (const id of targets) {
      if (last.has(id) && clock - last.get(id) < floorMs) {
        floors.push({ id, text });
        out.push({ sessionID: id, ok: false, reason: "floored" });
        continue;
      }
      last.set(id, clock);
      delivered.push({ id, text });
      out.push({ sessionID: id, ok: true, reason: "delivered" });
    }
    return out;
  }
  wake.synthetic = async (targets, text) => {
    syntheticCalls.push({ targets: [...targets], text });
    return targets.map((id) => ({ sessionID: id, ok: true, reason: "delivered" }));
  };
  const nudges = () => delivered.filter((d) => d.text.startsWith("[channels] new message in "));
  return { wake, delivered, floors, syntheticCalls, nudges, advance: (ms) => (clock += ms) };
}

function tmpOutbox() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "channels-notify-"));
  const dir = path.join(root, "outbox");
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function writeRecord(dir, file, rec) {
  fs.writeFileSync(path.join(dir, file), JSON.stringify(rec));
}

test("nudgeTargets keeps session seats, drops author, mentions and non-ses members", () => {
  const channel = {
    members: {
      user: { kind: "user" },
      ses_a: { kind: "session" },
      ses_b: { kind: "session" },
      ses_c: { kind: "session" },
      bot_x: { kind: "session" },
    },
  };
  assert.deepEqual(nudgeTargets(channel, ["ses_c"], "ses_a"), ["ses_b"]);
  assert.deepEqual(nudgeTargets(channel, [], "ses_b"), ["ses_a", "ses_c"]);
  assert.deepEqual(nudgeTargets(channel, ["ses_a", "ses_c"], "ses_a"), ["ses_b"]);
});

test("a GUI post nudges every other session seat once, minus mentions", async () => {
  const dir = tmpOutbox();
  const store = makeStore();
  const rec = fakeWake();
  const outbox = startOutbox({ store, dir, intervalMs: 0, wake: rec.wake });

  writeRecord(dir, "m.json", {
    key: "m-1",
    channel_id: "ch_1",
    from: "user",
    text: "hello @bob",
    mentions: ["ses_c"],
  });
  await outbox.tick();

  assert.equal(store.posts.length, 1);
  const nudges = rec.nudges();
  assert.deepEqual(nudges.map((d) => d.id), ["ses_a", "ses_b"]);
  assert.ok(!rec.delivered.some((d) => d.id === "user"), "the human seat is never woken");
  assert.ok(!nudges.some((d) => d.id === "ses_c"), "mentioned seat excluded");
  assert.equal(nudges[0].text, "[channels] new message in #general from user. Use channel_read.");
  assert.equal(rec.syntheticCalls.length, 0, "nudge goes through the prompt path, never synthetic");
  outbox.stop();
});

test("the 60 s floor suppresses the second nudge instead of queueing it", async () => {
  const dir = tmpOutbox();
  const store = makeStore();
  const rec = fakeWake();
  const outbox = startOutbox({ store, dir, intervalMs: 0, wake: rec.wake });

  writeRecord(dir, "one.json", { key: "m-1", channel_id: "ch_1", from: "user", text: "first" });
  await outbox.tick();
  assert.equal(rec.nudges().length, 3);
  assert.equal(rec.syntheticCalls.length, 0);

  rec.advance(30_000);
  writeRecord(dir, "two.json", { key: "m-2", channel_id: "ch_1", from: "user", text: "second" });
  await outbox.tick();
  assert.equal(rec.nudges().length, 3, "inside the floor: no duplicate prompt");
  assert.equal(rec.floors.length, 3);

  rec.advance(30_000);
  writeRecord(dir, "three.json", { key: "m-3", channel_id: "ch_1", from: "user", text: "third" });
  await outbox.tick();
  assert.equal(rec.nudges().length, 6, "after the floor: delivered again");
  outbox.stop();
});

test("channel_post nudges the same way, excluding poster and mentions", async () => {
  const store = makeStore();
  const rec = fakeWake();
  const tools = new Map();
  registerTools({ add: (t) => tools.set(t.name, t) }, { store, wake: rec.wake });
  const post = tools.get("channel_post");
  const res = JSON.parse(
    (
      await post.execute(
        { channel_id: "ch_1", text: "hi", mentions: ["ses_c"] },
        { sessionID: "ses_a", agent: "Worker" },
      )
    ).content,
  );

  assert.equal(res.ok, true);
  const nudges = rec.nudges();
  assert.deepEqual(nudges.map((d) => d.id), ["ses_b"]);
  assert.equal(nudges[0].text, "[channels] new message in #general from alice. Use channel_read.");
  assert.equal(rec.syntheticCalls.length, 0, "mention and nudge both use the prompt path");

  // A mention-only target still gets its existing prompt wake, not a nudge.
  const mention = JSON.parse(
    (
      await post.execute(
        { channel_id: "ch_1", text: "paging", mentions: ["ses_c"] },
        { sessionID: "ses_a", agent: "Worker" },
      )
    ).content,
  );
  assert.ok(!rec.nudges().some((d) => d.id === "ses_c"), "mentioned seat excluded from nudge");
  assert.ok(mention.woke.includes("ses_c"), "mention wake path unchanged");
});
