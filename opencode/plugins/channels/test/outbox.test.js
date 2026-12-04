import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { startOutbox, startOutboxSingleton, resetOutboxSingleton } from "../src/outbox.js";

function tmpDir() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "channels-outbox-"));
  const dir = path.join(root, "outbox");
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

// Read receipts live beside the chat outbox, exactly as startOutbox defaults.
function readDirFor(dir) {
  return path.join(path.dirname(dir), "outbox-read");
}

// Minimal store implementing only the frozen surface the outbox touches.
function fakeStore() {
  const channels = {
    ch_1: {
      id: "ch_1",
      name: "general",
      archived: false,
      seq: 5,
      members: {
        user: { member_id: "user", label: "user", kind: "user", last_read_seq: 0 },
        ses_asuka: { member_id: "ses_asuka", label: "asuka", kind: "session", last_read_seq: 0 },
        ses_bob: { member_id: "ses_bob", label: "bob", kind: "session", last_read_seq: 0 },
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
      if (!ch) {
        const err = new Error(`no channel '${id}'`);
        err.code = "no_channel";
        throw err;
      }
      const target = Math.min(Math.max(0, Number(seq) || 0), ch.seq);
      const row = ch.members[memberId];
      if (target > (Number(row.last_read_seq) || 0)) row.last_read_seq = target;
      reads.push({ channel_id: id, memberId, seq, result: row.last_read_seq });
      return row.last_read_seq;
    },
    async post(id, rec) {
      posts.push({ channel_id: id, ...rec });
      return { id: `cm-${posts.length}`, channel_id: id, seq: posts.length, ...rec };
    },
  };
}

function writeRecord(dir, file, rec) {
  const full = path.join(dir, file);
  fs.mkdirSync(path.dirname(full), { recursive: true });
  fs.writeFileSync(full, JSON.stringify(rec));
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test("invalid from is rejected and unlinked without posting", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "bad.json", { key: "bad", channel_id: "ch_1", from: "agent", text: "x" });
  await outbox.tick();
  assert.equal(store.posts.length, 0);
  assert.equal(fs.existsSync(path.join(dir, "bad.json")), false);
  outbox.stop();
});

test("a processed file is posted once and deleted", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "one.json", { key: "one", channel_id: "ch_1", from: "user", text: "hello" });
  await outbox.tick();
  assert.equal(store.posts.length, 1);
  assert.equal(store.posts[0].from, "user");
  assert.equal(store.posts[0].text, "hello");
  assert.equal(store.posts[0].client_key, "one", "chat records carry client_key for GUI reconciliation");
  assert.equal(fs.existsSync(path.join(dir, "one.json")), false);
  outbox.stop();
});

test("dedupe by key survives a restart", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const a = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "k.json", { key: "dup", channel_id: "ch_1", from: "user", text: "first" });
  await a.tick();
  a.stop();
  assert.equal(store.posts.length, 1);

  // Re-deliver the same key after a fresh start: must not post again.
  const b = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "k2.json", { key: "dup", channel_id: "ch_1", from: "user", text: "again" });
  await b.tick();
  b.stop();
  assert.equal(store.posts.length, 1);
  assert.equal(fs.existsSync(path.join(dir, "k2.json")), false);
});

test("concurrent ticks do not double post", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  // Slow the post so both ticks overlap.
  const original = store.post;
  store.post = async (...args) => {
    await sleep(20);
    return original(...args);
  };
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "c.json", { key: "conc", channel_id: "ch_1", from: "user", text: "once" });
  await Promise.all([outbox.tick(), outbox.tick()]);
  assert.equal(store.posts.length, 1);
  assert.equal(fs.existsSync(path.join(dir, "c.json")), false);
  outbox.stop();
});

test("timer fires while running and stop() clears it", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 20 });
  writeRecord(dir, "t1.json", { key: "t1", channel_id: "ch_1", from: "user", text: "a" });
  await sleep(80);
  assert.equal(store.posts.length, 1);
  assert.equal(fs.existsSync(path.join(dir, "t1.json")), false);

  outbox.stop();
  writeRecord(dir, "t2.json", { key: "t2", channel_id: "ch_1", from: "user", text: "b" });
  await sleep(80);
  assert.equal(store.posts.length, 1, "no post after stop()");
  assert.equal(fs.existsSync(path.join(dir, "t2.json")), true);
});

test("a second singleton start stops the old poller and runs the fresh code", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const realSet = globalThis.setInterval;
  const realClear = globalThis.clearInterval;
  const active = new Set();
  globalThis.setInterval = (fn, ms) => {
    const t = realSet(fn, ms);
    active.add(t);
    return t;
  };
  globalThis.clearInterval = (t) => {
    active.delete(t);
    return realClear(t);
  };
  try {
    const a = startOutboxSingleton({ store, dir, intervalMs: 20 });
    let oldStops = 0;
    const oldStop = a.stop;
    a.stop = function () {
      oldStops++;
      return oldStop.call(a);
    };
    const b = startOutboxSingleton({ store, dir, intervalMs: 20 });
    assert.equal(oldStops, 1, "the previous instance's stop() was invoked");
    assert.notEqual(a, b, "reload yields a fresh instance");

    writeRecord(dir, "s.json", { key: "single", channel_id: "ch_1", from: "user", text: "hi" });
    await b.tick();
    assert.equal(store.posts.length, 1);
    assert.equal(store.posts[0].text, "hi");
    assert.equal(fs.existsSync(path.join(dir, "s.json")), false);
    assert.equal(active.size, 1, "exactly one poller interval remains");
  } finally {
    globalThis.setInterval = realSet;
    globalThis.clearInterval = realClear;
    resetOutboxSingleton(dir);
  }
});

test("a read record advances the user cursor exactly once", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "r.json", { key: "read1", op: "read", channel_id: "ch_1", from: "user", seq: 3 });
  await outbox.tick();
  assert.equal(store.posts.length, 0, "read records are not posted as chat");
  assert.equal(store.reads.length, 1);
  assert.equal(store.reads[0].memberId, "user");
  assert.equal(store.reads[0].result, 3);
  assert.equal(fs.existsSync(path.join(dir, "r.json")), false);
  outbox.stop();
});

test("a read record with no seq advances to the channel tail", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "r.json", { key: "read-tail", op: "read", channel_id: "ch_1", from: "user" });
  await outbox.tick();
  assert.equal(store.reads.length, 1);
  assert.equal(store.reads[0].result, 5);
  outbox.stop();
});

test("a retried read record is a no-op after it was processed", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const a = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "r.json", { key: "read-dup", op: "read", channel_id: "ch_1", from: "user", seq: 2 });
  await a.tick();
  a.stop();
  assert.equal(store.reads.length, 1);

  const b = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "r2.json", { key: "read-dup", op: "read", channel_id: "ch_1", from: "user", seq: 2 });
  await b.tick();
  b.stop();
  assert.equal(store.reads.length, 1, "duplicate key is not processed again");
  assert.equal(fs.existsSync(path.join(dir, "r2.json")), false);
});

test("an unknown op is logged and skipped, never posted as chat", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const logs = [];
  const outbox = startOutbox({ store, dir, intervalMs: 0, log: (m) => logs.push(m) });
  writeRecord(dir, "x.json", { key: "bogus", op: "archive", channel_id: "ch_1", from: "user", text: "x" });
  await outbox.tick();
  assert.equal(store.posts.length, 0);
  assert.equal(store.reads.length, 0);
  assert.equal(fs.existsSync(path.join(dir, "x.json")), false);
  assert.ok(logs.some((l) => /unknown op/.test(l)), "unknown op is logged");
  outbox.stop();
});

test("an empty chat record is dropped, unlinked, and logged, never posted", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const logs = [];
  const outbox = startOutbox({ store, dir, intervalMs: 0, log: (m) => logs.push(m) });
  writeRecord(dir, "e.json", { key: "empty", channel_id: "ch_1", from: "user", text: "   " });
  await outbox.tick();
  assert.equal(store.posts.length, 0, "empty chat is not posted");
  assert.equal(fs.existsSync(path.join(dir, "e.json")), false, "empty chat file is unlinked");
  assert.ok(logs.some((l) => /empty chat dropped key=empty/.test(l)), "empty chat is logged");
  outbox.stop();
});

test("a read record still reaches markRead and does not post", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "rr.json", { key: "read-only", op: "read", channel_id: "ch_1", from: "user", seq: 4 });
  await outbox.tick();
  assert.equal(store.posts.length, 0, "read record does not post");
  assert.equal(store.reads.length, 1, "read record goes to markRead");
  assert.equal(fs.existsSync(path.join(dir, "rr.json")), false);
  outbox.stop();
});

test("a read receipt in outbox-read advances last_read_seq", async () => {
  const dir = tmpDir();
  const readDir = readDirFor(dir);
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(readDir, "read.json", { key: "read-dir", op: "read", channel_id: "ch_1", from: "user", seq: 3 });
  await outbox.tick();
  assert.equal(store.posts.length, 0, "read receipts never post");
  assert.equal(store.reads.length, 1);
  assert.equal(store.reads[0].result, 3);
  assert.equal(fs.existsSync(path.join(readDir, "read.json")), false, "receipt is unlinked");
  outbox.stop();
});

test("a chat record placed in outbox-read is logged, unlinked, and never posted", async () => {
  const dir = tmpDir();
  const readDir = readDirFor(dir);
  const store = fakeStore();
  const logs = [];
  const outbox = startOutbox({ store, dir, intervalMs: 0, log: (m) => logs.push(m) });
  writeRecord(readDir, "chat.json", { key: "chat-misplaced", channel_id: "ch_1", from: "user", text: "hi" });
  await outbox.tick();
  assert.equal(store.posts.length, 0, "non-read record in outbox-read must not post");
  assert.equal(store.reads.length, 0, "non-read record must not mark read");
  assert.equal(fs.existsSync(path.join(readDir, "chat.json")), false, "record is unlinked");
  assert.ok(logs.some((l) => /outbox-read/.test(l)), "the drop is logged");
  outbox.stop();
});

test("a malformed read record in outbox-read is dropped without effect", async () => {
  const dir = tmpDir();
  const readDir = readDirFor(dir);
  const store = fakeStore();
  const logs = [];
  const outbox = startOutbox({ store, dir, intervalMs: 0, log: (m) => logs.push(m) });
  writeRecord(readDir, "bad.json", { key: "bad-read", op: "read", channel_id: "ch_1", from: "agent", seq: 2 });
  await outbox.tick();
  assert.equal(store.posts.length, 0);
  assert.equal(store.reads.length, 0);
  assert.equal(fs.existsSync(path.join(readDir, "bad.json")), false);
  assert.ok(logs.some((l) => /from must be "user"/.test(l)));
  outbox.stop();
});

function wakeRecorder() {
  const calls = [];
  const wake = async (targets, text) => {
    calls.push({ targets: [...targets], text });
    return [...targets];
  };
  // Nudges now travel the same prompt path; split them from mention wakes by text.
  const isNudge = (c) => c.text.startsWith("[channels] new message in ");
  return { calls, wake, mentions: () => calls.filter((c) => !isNudge(c)), nudges: () => calls.filter(isNudge) };
}

test("a GUI @label in the text wakes that session once", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const rec = wakeRecorder();
  const outbox = startOutbox({ store, dir, intervalMs: 0, wake: rec.wake });
  writeRecord(dir, "m.json", { key: "m-text", channel_id: "ch_1", from: "user", text: "hey @asuka look" });
  await outbox.tick();
  assert.equal(store.posts.length, 1, "the post still lands");
  assert.deepEqual(store.posts[0].mentions, ["ses_asuka"], "text mention is resolved into ids");
  assert.deepEqual(rec.mentions().map((c) => c.targets), [["ses_asuka"]], "exactly one session woken once");
  assert.match(rec.mentions()[0].text, /\[channels\]/, "wake carries the unread line");
  outbox.stop();
});

test("a GUI explicit mention list wakes its session", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const rec = wakeRecorder();
  const outbox = startOutbox({ store, dir, intervalMs: 0, wake: rec.wake });
  writeRecord(dir, "m.json", { key: "m-list", channel_id: "ch_1", from: "user", text: "hi", mentions: ["@asuka"] });
  await outbox.tick();
  assert.equal(store.posts.length, 1);
  assert.deepEqual(store.posts[0].mentions, ["ses_asuka"]);
  assert.deepEqual(rec.mentions().map((c) => c.targets), [["ses_asuka"]]);
  outbox.stop();
});

test("a GUI @all wakes every session seat except user", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const rec = wakeRecorder();
  const outbox = startOutbox({ store, dir, intervalMs: 0, wake: rec.wake });
  writeRecord(dir, "m.json", { key: "m-all", channel_id: "ch_1", from: "user", text: "@all standup" });
  await outbox.tick();
  assert.equal(store.posts.length, 1);
  assert.deepEqual([...store.posts[0].mentions].sort(), ["ses_asuka", "ses_bob"]);
  const woken = rec.mentions().flatMap((c) => c.targets).sort();
  assert.deepEqual(woken, ["ses_asuka", "ses_bob"], "both sessions woken, user never is");
  assert.equal(fs.existsSync(path.join(dir, "m.json")), false);
  outbox.stop();
});

test("an unknown explicit mention is logged and the post still lands without a wake", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const rec = wakeRecorder();
  const logs = [];
  const outbox = startOutbox({ store, dir, intervalMs: 0, wake: rec.wake, log: (m) => logs.push(m) });
  writeRecord(dir, "m.json", { key: "m-ghost", channel_id: "ch_1", from: "user", text: "yo", mentions: ["@ghost"] });
  await outbox.tick();
  assert.equal(store.posts.length, 1, "unknown mention must not block the post");
  assert.deepEqual(store.posts[0].mentions, [], "unresolved mention falls back to none");
  assert.equal(rec.mentions().length, 0, "no mention wake (plain message still nudges idle seats)");
  assert.ok(logs.some((l) => /mention ignored/.test(l)), "the drop is logged");
  outbox.stop();
});

test("no wake is attempted when the poller has no wake dependency", async () => {
  const dir = tmpDir();
  const store = fakeStore();
  const outbox = startOutbox({ store, dir, intervalMs: 0 });
  writeRecord(dir, "m.json", { key: "m-nowake", channel_id: "ch_1", from: "user", text: "hey @asuka" });
  await outbox.tick();
  assert.equal(store.posts.length, 1);
  outbox.stop();
});
