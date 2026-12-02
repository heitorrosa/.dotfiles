// Tools + wake contract tests against an in-memory fake store.
// No dependency on src/store.js (lane A1 owns it).

import test from "node:test";
import assert from "node:assert/strict";

import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { registerTools, resolveMentions, wakeTargets } from "../src/tools.js";
import { createWake, formatWake } from "../src/wake.js";

// Isolated log files so tests never touch the real wake.log.
const tmpLog = () => join(mkdtempSync(join(tmpdir(), "wake-")), "wake.log");

const clone = (v) => JSON.parse(JSON.stringify(v));

function coded(code, message) {
  const e = new Error(message || code);
  e.code = code;
  return e;
}

function makeFakeStore({ now = () => Date.now() } = {}) {
  const channels = new Map();
  const messages = new Map();
  let n = 0;

  function get(id) {
    const ch = channels.get(id);
    if (!ch) throw coded("no_channel", `Unknown channel '${id}'.`);
    return ch;
  }
  function member(ch, memberId) {
    const seat = ch.members[memberId];
    if (!seat) throw coded("no_member", "Not a member of this channel.");
    return seat;
  }

  return {
    channels,
    messages,
    async init() {},
    async list(memberId) {
      return [...channels.values()]
        .filter((ch) => ch.members[memberId])
        .map(clone);
    },
    async get(id) {
      return clone(get(id));
    },
    async create({ name, created_by, label, kind = "session" }) {
      const id = `ch-${(++n).toString(16).padStart(8, "0")}`;
      const at = now();
      const ch = {
        id,
        name,
        created_by,
        created_at: at,
        archived: false,
        seq: 0,
        members: {
          [created_by]: {
            member_id: created_by,
            label: label || created_by,
            kind,
            joined_at: at,
            last_read_seq: 0,
            last_seen_ms: at,
          },
        },
      };
      channels.set(id, ch);
      messages.set(id, []);
      return clone(ch);
    },
    async join(id, member = {}) {
      const memberId = member.member_id;
      const { label, kind = "session" } = member;
      const ch = get(id);
      if (ch.members[memberId]) throw coded("already_member", "Already a member of this channel.");
      const at = now();
      ch.members[memberId] = {
        member_id: memberId,
        label: label || memberId,
        kind,
        joined_at: at,
        last_read_seq: ch.seq,
        last_seen_ms: at,
      };
      return clone(ch);
    },
    async leave(id, memberId) {
      const ch = get(id);
      member(ch, memberId);
      delete ch.members[memberId];
      return clone(ch);
    },
    async addMember(id, member = {}, _actor) {
      const memberId = member.member_id;
      const { label, kind = "session" } = member;
      const ch = get(id);
      if (ch.members[memberId]) throw coded("already_member", "Already a member of this channel.");
      const at = now();
      ch.members[memberId] = {
        member_id: memberId,
        label: label || memberId,
        kind,
        joined_at: at,
        last_read_seq: ch.seq,
        last_seen_ms: kind === "user" ? at : null,
      };
      return clone(ch);
    },
    async removeMember(id, memberId) {
      const ch = get(id);
      member(ch, memberId);
      delete ch.members[memberId];
      return clone(ch);
    },
    async archive(id) {
      const ch = get(id);
      ch.archived = true;
      return clone(ch);
    },
    async post(id, { from, author, text, mentions = [], reply_to = null } = {}) {
      const ch = get(id);
      ch.seq += 1;
      const msg = {
        id: `cm-${ch.seq}-${(n++).toString(16).padStart(6, "0")}`,
        channel_id: id,
        seq: ch.seq,
        from,
        author,
        text,
        ts: now(),
        mentions: Array.isArray(mentions) ? mentions : [],
        reply_to: reply_to || null,
      };
      messages.get(id).push(msg);
      const seat = ch.members[from];
      if (seat) seat.last_seen_ms = now();
      return clone(msg);
    },
    async read(id, { since = 0, limit = 50 } = {}) {
      const ch = get(id);
      const pending = messages
        .get(id)
        .filter((m) => m.seq > since)
        .sort((a, b) => a.seq - b.seq);
      const slice = pending.slice(0, limit);
      return {
        messages: clone(slice),
        hasMore: pending.length > slice.length,
        nextSeq: ch.seq + 1,
      };
    },
    async markRead(id, memberId, seq) {
      const ch = get(id);
      const seat = member(ch, memberId);
      seat.last_read_seq = Math.max(Number(seat.last_read_seq) || 0, Number(seq) || 0);
      return seat.last_read_seq;
    },
    async touch(id, memberId) {
      const ch = get(id);
      const seat = member(ch, memberId);
      seat.last_seen_ms = now();
      return clone(seat);
    },
  };
}

function makeHarness({ clock = { v: 1000 }, floor = 60000, perMin = 0, burst = 0 } = {}) {
  const store = makeFakeStore({ now: () => clock.v });
  const synthetic = [];
  const prompts = [];
  const ctx = {
    session: {
      async synthetic(o) {
        synthetic.push(o);
      },
      async prompt(o) {
        prompts.push(o);
      },
    },
  };
  const { wake } = createWake({ ctx, floorMs: floor, now: () => clock.v, logPath: tmpLog() });
  const tools = new Map();
  const order = [];
  registerTools(
    { add: (t) => (order.push(t.name), tools.set(t.name, t)) },
    { store, wake, config: { rate_limit_per_min: perMin, rate_limit_burst: burst } },
  );
  async function call(name, args, context = { sessionID: "ses_a", agent: "Worker" }) {
    const tool = tools.get(name);
    assert.ok(tool, `${name} is registered`);
    const res = await tool.execute(args || {}, context);
    return JSON.parse(res.content);
  }
  return { store, synthetic, prompts, tools, order, call, clock };
}

async function channel(h, name = "general") {
  const r = await h.call("channel_create", { name });
  assert.ok(r.id, JSON.stringify(r));
  return r.id;
}

test("registers the eight tools in contract order", () => {
  const h = makeHarness();
  assert.deepEqual(h.order, [
    "channel_list",
    "channel_create",
    "channel_join",
    "channel_leave",
    "channel_invite",
    "channel_kick",
    "channel_post",
    "channel_read",
  ]);
});

test("create / join / invite / kick / leave and owner-only invite/kick", async () => {
  const h = makeHarness();
  const id = await channel(h, "general");

  const list = await h.call("channel_list", {});
  assert.equal(list.channels.length, 1);
  assert.equal(list.channels[0].unread, 0);

  const joined = await h.call("channel_join", { channel_id: id, label: "bob" }, { sessionID: "ses_b" });
  assert.equal(joined.ok, true);
  assert.equal(joined.last_read_seq, 0);
  const again = await h.call("channel_join", { channel_id: id }, { sessionID: "ses_b" });
  assert.equal(again.ok, false);

  const notOwner = await h.call("channel_invite", { channel_id: id, member_id: "ses_d" }, { sessionID: "ses_b" });
  assert.equal(notOwner.ok, false);
  assert.match(notOwner.error, /Owner only/);

  const invited = await h.call("channel_invite", { channel_id: id, member_id: "ses_c", label: "carol" });
  assert.equal(invited.ok, true);

  const notOwnerKick = await h.call("channel_kick", { channel_id: id, member_id: "ses_c" }, { sessionID: "ses_b" });
  assert.equal(notOwnerKick.ok, false);

  assert.equal((await h.call("channel_kick", { channel_id: id, member_id: "ses_a" })).ok, false);
  assert.equal((await h.call("channel_kick", { channel_id: id, member_id: "ses_c" })).ok, true);

  assert.equal((await h.call("channel_leave", { channel_id: id }, { sessionID: "ses_b" })).ok, true);
  assert.equal((await h.call("channel_list", {}, { sessionID: "ses_b" })).channels.length, 0);
});

test("mention labels resolve case-insensitively; ambiguity and unknown are errors", async () => {
  const h = makeHarness();
  const id = await channel(h, "room");
  await h.call("channel_join", { channel_id: id, label: "bob" }, { sessionID: "ses_b" });
  await h.call("channel_join", { channel_id: id, label: "carol" }, { sessionID: "ses_c" });

  const byLabel = await h.call("channel_post", { channel_id: id, text: "hi", mentions: ["@Bob"] });
  assert.equal(byLabel.ok, true);
  assert.deepEqual(byLabel.woke, ["ses_b"]);

  const byId = await h.call("channel_post", { channel_id: id, text: "hi", mentions: ["ses_c"] });
  assert.deepEqual(byId.woke, ["ses_c"]);

  // Legacy duplicate label (the fake store skips validation) -> ambiguous.
  await h.call("channel_invite", { channel_id: id, member_id: "ses_d", label: "bob" });
  const ambiguous = await h.call("channel_post", { channel_id: id, text: "x", mentions: ["@bob"] });
  assert.equal(ambiguous.ok, false);
  assert.equal(ambiguous.error, "ambiguous_mention");
  assert.deepEqual(
    ambiguous.candidates.map((c) => c.member_id).sort(),
    ["ses_b", "ses_d"],
  );

  const unknown = await h.call("channel_post", { channel_id: id, text: "x", mentions: ["@nobody"] });
  assert.equal(unknown.ok, false);
  assert.equal(unknown.error, "unknown_mention");
  assert.ok(Array.isArray(unknown.candidates));
  assert.ok(unknown.candidates.includes("bob"));

  const ch = await h.store.get(id);
  assert.deepEqual(new Set(resolveMentions(ch, ["@all"], "ses_a").explicit), new Set(["ses_b", "ses_c", "ses_d"]));
});

test("@label#suffix disambiguates legacy duplicate labels", async () => {
  const h = makeHarness();
  const id = await channel(h, "suffix");
  await h.call("channel_join", { channel_id: id, label: "bob" }, { sessionID: "ses_b" });
  // Legacy duplicate injected behind the store's back (no uniqueness check).
  h.store.channels.get(id).members.ses_x = {
    member_id: "ses_x",
    label: "bob",
    kind: "session",
    joined_at: 1,
    last_read_seq: 0,
    last_seen_ms: null,
  };

  const bySuffix = await h.call("channel_post", { channel_id: id, text: "hi", mentions: ["@bob#es_b"] });
  assert.equal(bySuffix.ok, true);
  assert.deepEqual(bySuffix.woke, ["ses_b"]);

  const upper = await h.call("channel_post", { channel_id: id, text: "yo", mentions: ["@BOB#ES_X"] });
  assert.equal(upper.ok, true);
  assert.deepEqual(upper.woke, ["ses_x"]);

  const stored = h.store.messages.get(id).at(-1);
  assert.deepEqual(stored.mentions, ["ses_x"]);
});

test("@all wakes session members and never the author", async () => {
  const h = makeHarness();
  const id = await channel(h, "all");
  await h.call("channel_join", { channel_id: id, label: "bob" }, { sessionID: "ses_b" });
  await h.call("channel_join", { channel_id: id, label: "carol" }, { sessionID: "ses_c" });
  await h.call("channel_invite", { channel_id: id, member_id: "user" });

  const fromA = await h.call("channel_post", { channel_id: id, text: "hi", mentions: ["@all"] });
  assert.deepEqual(new Set(fromA.woke), new Set(["ses_b", "ses_c"]));
  assert.ok(!fromA.woke.includes("ses_a"));
  assert.ok(!fromA.woke.includes("user"), "the human seat is not an @all target");

  const fromB = await h.call("channel_post", { channel_id: id, text: "yo", mentions: ["@all"] }, { sessionID: "ses_b" });
  assert.ok(!fromB.woke.includes("ses_b"));
  assert.deepEqual(new Set(fromB.woke), new Set(["ses_a", "ses_c"]));

  const ch = await h.store.get(id);
  assert.deepEqual(new Set(wakeTargets(resolveMentions(ch, ["@all"], "ses_b"), null, null, "ses_b")), new Set(["ses_a", "ses_c"]));
});

test("reply wakes a user parent only; agent replies never wake", async () => {
  const h = makeHarness();
  const id = await channel(h, "replies");
  await h.call("channel_invite", { channel_id: id, member_id: "user" });
  await h.call("channel_join", { channel_id: id, label: "bob" }, { sessionID: "ses_b" });

  const userMsg = await h.store.post(id, { from: "user", author: "user", text: "question" });

  const agentReply = await h.call("channel_post", { channel_id: id, text: "answer", reply_to: userMsg.id });
  assert.ok(agentReply.woke.includes("user"), JSON.stringify(agentReply.woke));

  const replyToAgent = await h.call(
    "channel_post",
    { channel_id: id, text: "follow-up", reply_to: agentReply.id },
    { sessionID: "ses_b" },
  );
  assert.ok(!replyToAgent.woke.includes("ses_a"), JSON.stringify(replyToAgent.woke));
  assert.deepEqual(replyToAgent.woke, []);
});

test("wake shape, 60 s floor, non-ses skip and prompt fallback", async () => {
  const clock = { v: 1000 };
  const synthetic = [];
  const ctx = { session: { async synthetic(o) { synthetic.push(o); } } };
  const { wake } = createWake({ ctx, floorMs: 60000, now: () => clock.v, logPath: tmpLog() });

  assert.equal(
    formatWake({ total: 3, channels: [{ name: "alpha", unread: 2 }, { name: "beta", unread: 1 }] }),
    "[channels] 3 unread: #alpha(2), #beta(1). Use channel_read.",
  );

  assert.deepEqual(await wake(["ses_b", "user", "ses_b"], "second"), [
    { sessionID: "ses_b", ok: true, reason: "delivered" },
    { sessionID: "user", ok: false, reason: "skipped" },
    { sessionID: "ses_b", ok: false, reason: "skipped" },
  ]);
  assert.equal(synthetic.length, 1);
  assert.equal(synthetic[0].sessionID, "ses_b");
  assert.equal(synthetic[0].text, "second");

  clock.v = 60000;
  assert.deepEqual(await wake(["ses_b"], "floored"), [
    { sessionID: "ses_b", ok: false, reason: "floored" },
  ]);
  assert.equal(synthetic.length, 1);

  clock.v = 61000;
  assert.deepEqual(await wake(["ses_b"], "allowed"), [
    { sessionID: "ses_b", ok: true, reason: "delivered" },
  ]);
  assert.equal(synthetic.length, 2);
  assert.equal(synthetic[1].text, "allowed");

  const prompts = [];
  const promptWake = createWake({
    ctx: { session: { async prompt(o) { prompts.push(o); } } },
    floorMs: 0,
    now: () => 0,
    logPath: tmpLog(),
  }).wake;
  assert.deepEqual(await promptWake(["ses_q"], "p"), [
    { sessionID: "ses_q", ok: true, reason: "delivered" },
  ]);
  assert.deepEqual(prompts, [{ sessionID: "ses_q", text: "p", delivery: "steer" }]);
});

test("posts wake a mentioned seat with one aggregated unread line", async () => {
  const h = makeHarness();
  const alpha = await channel(h, "alpha");
  await h.call("channel_join", { channel_id: alpha, label: "bob" }, { sessionID: "ses_b" });

  await h.call("channel_post", { channel_id: alpha, text: "one", mentions: ["ses_b"] });
  assert.equal(h.prompts.length, 1);
  assert.equal(h.prompts[0].sessionID, "ses_b");
  assert.equal(h.prompts[0].text, "[channels] 1 unread: #alpha(1). Use channel_read.");
  assert.equal(h.prompts[0].delivery, "steer");

  h.clock.v = 2000;
  const floored = await h.call("channel_post", { channel_id: alpha, text: "two", mentions: ["ses_b"] });
  assert.equal(h.prompts.length, 1, "floored within 60 s");
  assert.deepEqual(floored.wakes, [{ sessionID: "ses_b", ok: false, reason: "floored" }]);

  const beta = await channel(h, "beta");
  await h.call("channel_join", { channel_id: beta, label: "bob" }, { sessionID: "ses_b" });
  h.clock.v = 62000;
  const delivered = await h.call("channel_post", { channel_id: beta, text: "three", mentions: ["ses_b"] });
  assert.equal(h.prompts.length, 2);
  assert.deepEqual(delivered.wakes, [{ sessionID: "ses_b", ok: true, reason: "delivered" }]);
  assert.equal(h.prompts[1].text, "[channels] 3 unread: #alpha(2), #beta(1). Use channel_read.");
});

test("rate limit per seat; 0 disables", async () => {
  const limited = makeHarness({ perMin: 1, burst: 1 });
  const id = await channel(limited, "spam");
  assert.equal((await limited.call("channel_post", { channel_id: id, text: "1" })).ok, true);
  const blocked = await limited.call("channel_post", { channel_id: id, text: "2" });
  assert.equal(blocked.ok, false);
  assert.match(blocked.error, /Rate limit/);

  const off = makeHarness({ perMin: 0, burst: 0 });
  const id2 = await channel(off, "free");
  for (let i = 0; i < 40; i++) {
    assert.equal((await off.call("channel_post", { channel_id: id2, text: `m${i}` })).ok, true);
  }
});

test("non-member post is refused", async () => {
  const h = makeHarness();
  const id = await channel(h, "private");
  const r = await h.call("channel_post", { channel_id: id, text: "hi" }, { sessionID: "ses_x" });
  assert.equal(r.ok, false);
  assert.match(r.error, /Not a member/);
});

test("read advances the cursor, pages, and reports remaining unread", async () => {
  const h = makeHarness();
  const id = await channel(h, "paging");
  for (let i = 0; i < 5; i++) await h.call("channel_post", { channel_id: id, text: `old${i}` });
  const join = await h.call("channel_join", { channel_id: id }, { sessionID: "ses_b" });
  assert.equal(join.last_read_seq, 5, "join has no backlog");

  for (let i = 0; i < 3; i++) await h.call("channel_post", { channel_id: id, text: `new${i}` });

  const page1 = await h.call("channel_read", { channel_id: id, limit: 2 }, { sessionID: "ses_b" });
  assert.deepEqual(page1.messages.map((m) => m.seq), [6, 7]);
  assert.equal(page1.has_more, true);
  assert.equal(page1.unread, 1);
  assert.equal(page1.next_seq, 9);
  assert.equal(page1.last_read_seq, 7);

  const page2 = await h.call("channel_read", { channel_id: id, limit: 2 }, { sessionID: "ses_b" });
  assert.deepEqual(page2.messages.map((m) => m.seq), [8]);
  assert.equal(page2.has_more, false);
  assert.equal(page2.unread, 0);
  assert.equal(page2.last_read_seq, 8);

  const list = await h.call("channel_list", {}, { sessionID: "ses_b" });
  assert.equal(list.channels[0].unread, 0);
  assert.equal(list.channels[0].last_read_seq, 8);
});

test("archived channel rejects posts", async () => {
  const h = makeHarness();
  const id = await channel(h, "old");
  await h.store.archive(id);
  const r = await h.call("channel_post", { channel_id: id, text: "nope" });
  assert.equal(r.ok, false);
  assert.match(r.error, /archived/i);
});
