import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { createStore } from "../src/store.js";
import { newChannelId, newMessageId } from "../src/ids.js";

function fresh() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "channels-store-"));
  const store = createStore({ dir });
  return { dir, store };
}

async function ready() {
  const { dir, store } = fresh();
  await store.init();
  return { dir, store };
}

async function make(store, memberId = "ses_a", label = "a") {
  return store.create({ name: "room", created_by: memberId, label });
}

function code(name) {
  return (err) => err && err.code === name;
}

test("ids: frozen shapes", () => {
  assert.match(newChannelId(Date.now()), /^ch-[0-9a-f]{8}$/);
  assert.match(newMessageId(7), /^cm-7-[0-9a-f]{6}$/);
  assert.notEqual(newChannelId(Date.now()), newChannelId(Date.now()));
});

test("create / join / leave seat lifecycle", async () => {
  const { store } = await ready();
  const ch = await make(store);
  assert.match(ch.id, /^ch-[0-9a-f]{8}$/);
  assert.equal(ch.name, "room");
  assert.equal(ch.created_by, "ses_a");
  assert.equal(ch.seq, 0);
  assert.equal(ch.archived, false);
  assert.equal(ch.members.ses_a.member_id, "ses_a");
  assert.equal(ch.members.ses_a.kind, "session");
  assert.equal(ch.members.ses_a.last_read_seq, 0);

  const joined = await store.join(ch.id, { member_id: "ses_b", label: "bob" });
  assert.equal(joined.members.ses_b.label, "bob");
  assert.equal(joined.members.ses_b.last_read_seq, 0);

  const after = await store.get(ch.id);
  assert.deepEqual(Object.keys(after.members).sort(), ["ses_a", "ses_b"]);
  assert.equal((await store.list("ses_b")).length, 1);
  assert.equal((await store.list("ses_c")).length, 0);
  assert.equal((await store.list()).length, 1);

  const left = await store.leave(ch.id, "ses_b");
  assert.equal(left.members.ses_b, undefined);
  assert.equal((await store.list("ses_b")).length, 0);
});

test("seq is monotonic under 20 concurrent posts", async () => {
  const { store } = await ready();
  const ch = await make(store);
  const msgs = await Promise.all(
    Array.from({ length: 20 }, (_, i) => store.post(ch.id, { from: "ses_a", text: `m${i}` })),
  );
  const seqs = msgs.map((m) => m.seq).sort((a, b) => a - b);
  assert.deepEqual(seqs, Array.from({ length: 20 }, (_, i) => i + 1));
  assert.equal((await store.get(ch.id)).seq, 20);
});

test("jsonl is append-only: one line per message, ids match seq", async () => {
  const { store } = await ready();
  const ch = await make(store);
  for (let i = 0; i < 5; i++) await store.post(ch.id, { from: "ses_a", text: `n${i}` });
  const raw = fs.readFileSync(store.messagesPath(ch.id), "utf8");
  const lines = raw.split("\n").filter(Boolean);
  assert.equal(lines.length, 5);
  const rows = lines.map((l) => JSON.parse(l));
  assert.deepEqual(rows.map((r) => r.seq), [1, 2, 3, 4, 5]);
  assert.match(rows[0].id, /^cm-1-[0-9a-f]{6}$/);
  assert.equal(rows[0].channel_id, ch.id);
  assert.equal(rows[0].from, "ses_a");
  assert.equal(rows[0].author, "a");
  assert.deepEqual(rows[0].mentions, []);
  assert.equal(rows[0].reply_to, null);
  assert.equal(typeof rows[0].ts, "number");
});

test("index.json is atomic and leaves no tmp files", async () => {
  const { dir, store } = await ready();
  const ch = await make(store);
  await store.join(ch.id, { member_id: "ses_b", label: "b" });
  await store.post(ch.id, { from: "ses_a", text: "hi" });
  const raw = fs.readFileSync(store.indexPath(), "utf8");
  assert.doesNotThrow(() => JSON.parse(raw));
  const leftovers = fs.readdirSync(dir).filter((f) => f.endsWith(".tmp"));
  assert.deepEqual(leftovers, []);
});

test("read pages with hasMore and never mutates the seat", async () => {
  const { store } = await ready();
  const ch = await make(store);
  for (let i = 0; i < 5; i++) await store.post(ch.id, { from: "ses_a", text: `m${i}` });

  const p1 = await store.read(ch.id, { since: 0, limit: 2 });
  assert.deepEqual(p1.messages.map((m) => m.seq), [1, 2]);
  assert.equal(p1.hasMore, true);
  assert.equal(p1.nextSeq, 2);

  const p2 = await store.read(ch.id, { since: p1.nextSeq, limit: 2 });
  assert.deepEqual(p2.messages.map((m) => m.seq), [3, 4]);
  assert.equal(p2.hasMore, true);
  assert.equal(p2.nextSeq, 4);

  const p3 = await store.read(ch.id, { since: p2.nextSeq, limit: 2 });
  assert.deepEqual(p3.messages.map((m) => m.seq), [5]);
  assert.equal(p3.hasMore, false);
  assert.equal(p3.nextSeq, 5);

  // read() did not advance the cursor.
  assert.equal((await store.get(ch.id)).members.ses_a.last_read_seq, 0);
});

test("markRead clamps and never regresses", async () => {
  const { store } = await ready();
  const ch = await make(store);
  for (let i = 0; i < 3; i++) await store.post(ch.id, { from: "ses_a", text: `m${i}` });

  assert.equal(await store.markRead(ch.id, "ses_a", 2), 2);
  assert.equal(await store.markRead(ch.id, "ses_a", 1), 2, "must not regress");
  assert.equal(await store.markRead(ch.id, "ses_a", 999), 3, "clamped to channel seq");
  assert.equal((await store.get(ch.id)).members.ses_a.last_read_seq, 3);
});

test("archive flips the flag and is owner-only", async () => {
  const { store } = await ready();
  const ch = await make(store);
  await store.join(ch.id, { member_id: "ses_b" });
  await assert.rejects(store.archive(ch.id, "ses_b"), code("not_owner"));
  const archived = await store.archive(ch.id, "ses_a");
  assert.equal(archived.archived, true);
  assert.equal((await store.get(ch.id)).archived, true);
});

test("error codes are the frozen four", async () => {
  const { store } = await ready();
  const ch = await make(store);
  await store.join(ch.id, { member_id: "ses_b" });

  await assert.rejects(store.get("ch_missing"), code("no_channel"));
  await assert.rejects(store.join(ch.id, { member_id: "ses_b" }), code("already_member"));
  await assert.rejects(store.leave(ch.id, "ses_c"), code("no_member"));
  await assert.rejects(store.post(ch.id, { from: "ses_c", text: "x" }), code("no_member"));
  await assert.rejects(store.removeMember(ch.id, "ses_b", { actor: "ses_b" }), code("not_owner"));
  await assert.rejects(store.removeMember(ch.id, "ses_a", { actor: "ses_a" }), code("not_owner"));
  await assert.rejects(store.archive(ch.id, "ses_b"), code("not_owner"));
});

test("addMember/removeMember enforce owner", async () => {
  const { store } = await ready();
  const ch = await make(store);
  await assert.rejects(store.addMember(ch.id, { member_id: "ses_c" }, "ses_b"), code("not_owner"));
  const added = await store.addMember(ch.id, { member_id: "ses_c", label: "c" }, "ses_a");
  assert.equal(added.members.ses_c.label, "c");
  const removed = await store.removeMember(ch.id, "ses_c", { actor: "ses_a" });
  assert.equal(removed.members.ses_c, undefined);
});

test("seat labels are unique per channel, case-insensitively", async () => {
  const { store } = await ready();
  const ch = await make(store, "ses_a", "Alice");

  await assert.rejects(
    store.join(ch.id, { member_id: "ses_b", label: " alice " }),
    code("label_taken"),
  );
  await store.join(ch.id, { member_id: "ses_b", label: "bob" });
  await assert.rejects(
    store.addMember(ch.id, { member_id: "ses_c", label: "BOB" }, "ses_a"),
    (err) => err.code === "label_taken" && /ses_b/.test(err.message),
  );

  const ok = await store.addMember(ch.id, { member_id: "ses_c", label: "carol" }, "ses_a");
  assert.equal(ok.members.ses_c.label, "carol");
});

test("restart from disk keeps channels, seq, messages and cursors", async () => {
  const { dir, store } = await ready();
  const ch = await make(store);
  await store.join(ch.id, { member_id: "ses_b", label: "b" });
  for (let i = 0; i < 3; i++) await store.post(ch.id, { from: "ses_a", text: `m${i}` });
  await store.markRead(ch.id, "ses_b", 2);

  const reopened = createStore({ dir });
  await reopened.init();
  const back = await reopened.get(ch.id);
  assert.equal(back.seq, 3);
  assert.equal(back.members.ses_b.last_read_seq, 2);
  assert.deepEqual((await reopened.read(ch.id)).messages.map((m) => m.seq), [1, 2, 3]);

  // Sequence continues after restart.
  const next = await reopened.post(ch.id, { from: "ses_a", text: "m3" });
  assert.equal(next.seq, 4);
});

test("100 posts do not rewrite index.json per post while seq advances", async () => {
  const { store } = await ready();
  const ch = await make(store);

  const origRename = fs.renameSync;
  let indexWrites = 0;
  fs.renameSync = (from, to) => {
    if (String(to).endsWith("index.json")) indexWrites++;
    return origRename(from, to);
  };
  try {
    for (let i = 1; i <= 100; i++) {
      const msg = await store.post(ch.id, { from: "ses_a", text: `p${i}` });
      assert.equal(msg.seq, i);
    }
  } finally {
    fs.renameSync = origRename;
  }

  // At most one debounced flush per 250ms window, never one per post.
  assert.ok(indexWrites <= 4, `index.json rewritten ${indexWrites} times for 100 posts`);
  assert.equal((await store.get(ch.id)).seq, 100);

  // close() flushes the pending metadata so the index matches the state.
  store.close();
  const onDisk = JSON.parse(fs.readFileSync(store.indexPath(), "utf8"));
  assert.equal(onDisk.channels[ch.id].seq, 100);
});

test("client_key round-trips and getByClientKey dedupes a retried send", async () => {
  const { store } = await ready();
  const ch = await make(store);
  const msg = await store.post(ch.id, { from: "ses_a", text: "hi", client_key: "key-1" });
  assert.equal(msg.client_key, "key-1");

  const found = await store.getByClientKey(ch.id, "key-1");
  assert.equal(found.id, msg.id);
  assert.equal(found.client_key, "key-1");
  assert.equal(await store.getByClientKey(ch.id, "other"), null);

  const page = await store.read(ch.id, { since: 0 });
  assert.equal(page.messages[0].client_key, "key-1");
});

test("getMessage returns a row by id for reply_to", async () => {
  const { store } = await ready();
  const ch = await make(store);
  const first = await store.post(ch.id, { from: "ses_a", text: "q" });
  const reply = await store.post(ch.id, { from: "ses_a", text: "a", reply_to: first.id });
  assert.equal(reply.reply_to, first.id);

  const row = await store.getMessage(ch.id, first.id);
  assert.equal(row.id, first.id);
  assert.equal(row.text, "q");
  assert.equal(await store.getMessage(ch.id, "cm-9-000000"), null);
});

test("markRead no-op leaves index.json untouched", async () => {
  const { store } = await ready();
  const ch = await make(store);
  for (let i = 0; i < 3; i++) await store.post(ch.id, { from: "ses_a", text: `m${i}` });

  assert.equal(await store.markRead(ch.id, "ses_a", 2), 2);
  const before = fs.statSync(store.indexPath());
  await new Promise((r) => setTimeout(r, 10));

  assert.equal(await store.markRead(ch.id, "ses_a", 2), 2);
  assert.equal(await store.markRead(ch.id, "ses_a", 1), 2);
  const after = fs.statSync(store.indexPath());
  assert.equal(after.mtimeMs, before.mtimeMs);
  assert.equal(after.size, before.size);
});

test("index cache picks up an external rewrite", async () => {
  const { store } = await ready();
  const ch = await make(store);
  store.close();

  const raw = JSON.parse(fs.readFileSync(store.indexPath(), "utf8"));
  raw.channels[ch.id].name = "renamed-room";
  fs.writeFileSync(store.indexPath(), JSON.stringify(raw, null, 2));

  assert.equal((await store.get(ch.id)).name, "renamed-room");
});
