// Mention gate: an unread @mention blocks non-channel tools until channel_read
// advances the cursor. Fake store + fake ctx.tool.hook, injected ToolError.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createMentionGate } from "../src/gate.js";
import { registerChannelsHooks } from "../src/hooks.js";

class ToolError extends Error {
  constructor(opts) {
    super(opts && opts.message);
  }
}

function fakeStore({ channels = [], messages = {}, throwOn } = {}) {
  return {
    list: async (sid) => {
      if (throwOn === "list") throw new Error("boom-list");
      return channels.filter((ch) => ch.members && ch.members[sid]);
    },
    read: async (id, { since = 0, limit = 50 } = {}) => {
      if (throwOn === "read") throw new Error("boom-read");
      const rows = (messages[id] || []).filter((m) => m.seq > since);
      return { messages: rows.slice(0, limit), hasMore: rows.length > limit };
    },
  };
}

function hookCtx() {
  const hookFns = {};
  const disposed = [];
  const ctx = {
    tool: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => disposed.push(name) };
      },
    },
  };
  return { hookFns, disposed, ctx };
}

test("unread mention blocks", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] },
  });
  const gate = createMentionGate({ store });
  const verdict = await gate.beforeTool({ tool: "bash", sessionID: "ses_a" });
  assert.equal(verdict.block, true);
  assert.equal(
    verdict.content,
    "[channels] MENTION GATE: 1 unread mention(s) in #build. Call channel_read before using other tools.",
  );
});

test("channel_* tools pass", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] },
  });
  const gate = createMentionGate({ store });
  for (const tool of ["channel_read", "channel_post", "channel_list"]) {
    assert.equal(await gate.beforeTool({ tool, sessionID: "ses_a" }), undefined);
  }
});

test("non-mentioned unread does not block", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 0 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: [] }, { seq: 3, from: "ses_a", mentions: ["ses_a"] }] },
  });
  const gate = createMentionGate({ store });
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "ses_a" }), undefined);
});

test("channel_read clearing the cursor lifts the block", async () => {
  const channels = [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }];
  const messages = { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] };
  const store = fakeStore({ channels, messages });
  const gate = createMentionGate({ store });
  assert.equal((await gate.beforeTool({ tool: "bash", sessionID: "ses_a" })).block, true);
  // channel_read advances last_read_seq past the mention
  channels[0].members.ses_a.last_read_seq = 3;
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "ses_a" }), undefined);
});

test("user seat never blocks", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { user: { last_read_seq: 0 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["user"] }] },
  });
  const gate = createMentionGate({ store });
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "user" }), undefined);
});

test("store throwing fails open", async () => {
  const gate = createMentionGate({ store: fakeStore({ throwOn: "list" }), log: () => {} });
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "ses_a" }), undefined);
  const gate2 = createMentionGate({
    store: fakeStore({
      throwOn: "read",
      channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 0 } } }],
    }),
    log: () => {},
  });
  assert.equal(await gate2.beforeTool({ tool: "bash", sessionID: "ses_a" }), undefined);
});

test("execute.before throws ToolError with the block message", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] },
  });
  const { hookFns, disposed, ctx } = hookCtx();
  const hooks = await registerChannelsHooks(ctx, { store, toolError: ToolError });
  const ev = { tool: "bash", sessionID: "ses_a" };
  await assert.rejects(
    () => hookFns["execute.before"](ev),
    (e) => e instanceof ToolError && /MENTION GATE/.test(e.message),
  );
  assert.equal(ev.blocked, true);
  assert.match(ev.blockReason, /MENTION GATE/);
  await hooks.dispose();
  assert.ok(disposed.includes("execute.before"));
  assert.ok(disposed.includes("execute.after"));
});

test("execute.before passes other tool errors through as non-refusals", async () => {
  const store = fakeStore({ throwOn: "list" });
  const { hookFns, ctx } = hookCtx();
  await registerChannelsHooks(ctx, { store, toolError: ToolError, log: () => {} });
  await hookFns["execute.before"]({ tool: "bash", sessionID: "ses_a" });
});

test("namespaced channel tools pass", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] },
  });
  const gate = createMentionGate({ store });
  assert.equal(await gate.beforeTool({ tool: "channels.channel_read", sessionID: "ses_a" }), undefined);
  assert.equal(await gate.beforeTool({ tool: "mcp__channels__channel_read", sessionID: "ses_a" }), undefined);
});

test("execute wrapping a channel tool passes", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] },
  });
  const gate = createMentionGate({ store });
  assert.equal(await gate.beforeTool({
    tool: "execute", sessionID: "ses_a",
    input: { code: "await tools.channels.channel_read({ id: 'c1' })" },
  }), undefined);
});

test("execute with no channel text still blocks", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_a: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_a"] }] },
  });
  const gate = createMentionGate({ store });
  const v = await gate.beforeTool({ tool: "execute", sessionID: "ses_a", input: { code: "1 + 1" } });
  assert.equal(v.block, true);
});

test("channel_read with unread mention arms a one-shot ack", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_ack_read: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_ack_read"] }] },
  });
  const gate = createMentionGate({ store });
  assert.equal(await gate.beforeTool({ tool: "channel_read", sessionID: "ses_ack_read" }), undefined);
  const v = await gate.beforeTool({ tool: "bash", sessionID: "ses_ack_read" });
  assert.equal(v.block, true);
  assert.equal(
    v.content,
    "[channels] ACK REQUIRED: post a one-line update in #build with channel_post before using other tools.",
  );
});

test("channel_post clears the ack and shell passes", async () => {
  const channels = [{ id: "c1", name: "build", seq: 3, members: { ses_ack_post: { last_read_seq: 1 } } }];
  const store = fakeStore({
    channels,
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_ack_post"] }] },
  });
  const gate = createMentionGate({ store });
  await gate.beforeTool({ tool: "channel_read", sessionID: "ses_ack_post" });
  // channel_read advances the cursor in the real store; simulate that here.
  channels[0].members.ses_ack_post.last_read_seq = 3;
  assert.equal((await gate.beforeTool({ tool: "bash", sessionID: "ses_ack_post" })).block, true);
  assert.equal(await gate.beforeTool({ tool: "channel_post", sessionID: "ses_ack_post" }), undefined);
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "ses_ack_post" }), undefined);
});

test("ack expires after the 15 minute TTL", async () => {
  const gate = createMentionGate({ store: fakeStore() });
  gate.armAck("ses_ack_ttl", { id: "c1", name: "build" }, Date.now() - 15 * 60 * 1000);
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "ses_ack_ttl" }), undefined);
});

test("mention_ack false disables arming", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_ack_off: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_ack_off"] }] },
  });
  const gate = createMentionGate({ store, config: { mention_ack: false } });
  assert.equal(await gate.beforeTool({ tool: "channel_read", sessionID: "ses_ack_off" }), undefined);
  const v = await gate.beforeTool({ tool: "bash", sessionID: "ses_ack_off" });
  assert.ok(v && !/ACK REQUIRED/.test(v.content));
});

test("circuit breaker passes one call after 3 blocks", async () => {
  const store = fakeStore({
    channels: [{ id: "c1", name: "build", seq: 3, members: { ses_break: { last_read_seq: 1 } } }],
    messages: { c1: [{ seq: 2, from: "ses_b", mentions: ["ses_break"] }] },
  });
  const logs = [];
  const gate = createMentionGate({ store, log: (m) => logs.push(String(m)) });
  for (let i = 0; i < 3; i++) {
    assert.equal((await gate.beforeTool({ tool: "bash", sessionID: "ses_break" })).block, true);
  }
  assert.equal(await gate.beforeTool({ tool: "bash", sessionID: "ses_break" }), undefined);
  assert.ok(logs.includes("mention gate breaker: passing one call"));
  assert.equal((await gate.beforeTool({ tool: "bash", sessionID: "ses_break" })).block, true);
});
