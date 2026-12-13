// Board unread delivery: board_read persists a per-session cursor, and a
// completed board_post result carries a count plus up to 5 unread previews.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore, lastReadSeq } from "../src/store.js";
import { registerTools } from "../src/tools.js";
import { registerHooks } from "../src/hooks.js";

// Keep this file's logging in a temp dir, never the production board logs.
const savedLogEnv = {
  BOARD_HOOK_TRACE_LOG: process.env.BOARD_HOOK_TRACE_LOG,
  BOARD_ADMISSION_LOG: process.env.BOARD_ADMISSION_LOG,
};
let logDir;
beforeEach(() => {
  delete globalThis.__BOARD_HOOKS_LIVE__;
  logDir = fs.mkdtempSync(path.join(os.tmpdir(), "unread-logs-"));
  process.env.BOARD_HOOK_TRACE_LOG = path.join(logDir, "hook-trace.log");
  process.env.BOARD_ADMISSION_LOG = path.join(logDir, "admission.log");
});
afterEach(() => {
  delete globalThis.__BOARD_HOOKS_LIVE__;
  for (const [key, value] of Object.entries(savedLogEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  fs.rmSync(logDir, { recursive: true, force: true });
});

const ROOT = "board-unread";
const SID = "ses-unread-1";
const OTHER = "ses-unread-2";

function msg(seq, to, type, body) {
  return { id: "msg-" + seq + "-x", seq, from: OTHER, to, type, body, reply_to: null, ts: seq };
}

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-unread-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const store = new BoardStore({ dir });
  store.writeBind({ [SID]: ROOT });
  store.writeBoard(ROOT, {
    root: ROOT,
    next_seq: 1,
    messages: [],
    participants: [SID],
    dedupe: {},
    read_cursors: {},
  });
  return { dir, store };
}

function seed(store, messages, cursors = {}) {
  store.writeBoard(ROOT, {
    root: ROOT,
    next_seq: messages.length ? messages[messages.length - 1].seq + 1 : 1,
    messages,
    participants: [SID],
    dedupe: {},
    read_cursors: cursors,
  });
}

function tools(store) {
  const map = new Map();
  registerTools(
    { add: (def) => map.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store,
      tasks: { list: () => [], get: () => null, addPost: async () => {} },
      config: { rate_limit_per_min: 0 },
    },
  );
  return map;
}

async function hooks(t, store) {
  const hookFns = {};
  const ctx = {
    tool: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
      },
    },
    session: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
      },
    },
    event: {
      subscribe: async function* () {
        /* no events */
      },
    },
  };
  const admission = { beforeTool: async () => undefined, afterTool: async () => undefined };
  const task = { id: "t-unread-1", session_id: SID, status: "running" };
  const deps = {
    config: { root: ROOT },
    store,
    tasks: { list: () => [task], get: () => task, addPost: async () => {} },
    liveness: { ingest() {}, seed() {}, snapshot: () => null, onSessionIdle: async () => {} },
    admission,
    reviewGate: { beforeTool: () => undefined, afterTool() {} },
    statusGate: { beforeTool: () => undefined, afterTool: () => false, dispose() {} },
    wake: async () => {},
    importAdmission: async () => ({ createAdmission: () => admission }),
    log: () => {},
    rootsFromStore: () => [],
    resolveRootSync: () => ROOT,
  };
  await registerHooks(ctx, deps);
  return hookFns;
}

test("board_read persists the last returned seq as the caller's cursor", async (t) => {
  const { store } = fixture(t);
  seed(store, [msg(1, "main", "INFO", "one"), msg(2, SID, "ASK", "two"), msg(3, "ALL", "INFO", "three")]);

  const read = tools(store).get("board_read");
  const first = await read.execute({}, { sessionID: SID });
  const out = JSON.parse(first.content);
  assert.equal(out.messages.length, 3);
  assert.equal(lastReadSeq(store.readBoard(ROOT), SID), 3);

  // Read up to the cursor: empty slice must not move the cursor.
  const second = await read.execute({ since: "msg-3-x" }, { sessionID: SID });
  assert.equal(JSON.parse(second.content).messages.length, 0);
  assert.equal(lastReadSeq(store.readBoard(ROOT), SID), 3);
});

test("a successful board_post buffers unread previews for the next context event, not the tool result", async (t) => {
  const { store } = fixture(t);
  seed(store, [
    msg(1, "main", "INFO", "not mine"),
    msg(2, SID, "ASK", "hello\nworld"),
    msg(3, "t-unread-1", "INFO", "task addressed"),
    msg(4, "ALL", "INFO", "broadcast"),
  ], { [SID]: 1 });

  const hookFns = await hooks(t, store);
  const result = { content: JSON.stringify({ ok: true }) };
  await hookFns["execute.after"]({ tool: "board_post", sessionID: SID, status: "completed", result });

  assert.doesNotMatch(result.content, /unread message\(s\)/, "the footer must not leak into the tool result");

  const event = { sessionID: SID, system: [] };
  await hookFns["context"](event);
  const injected = event.system.map((p) => p.text).join("\n");
  assert.match(injected, /2 unread message\(s\) addressed to you since seq 1/);
  assert.match(injected, /2 \| ses-unread-2 \| ASK \| hello world/);
  assert.match(injected, /3 \| ses-unread-2 \| INFO \| task addressed/);
  assert.match(injected, /Call board_read/);
  assert.doesNotMatch(injected, /not mine/);
  assert.doesNotMatch(injected, /broadcast/);
  // Reading stays explicit: the hook must not advance the cursor.
  assert.equal(lastReadSeq(store.readBoard(ROOT), SID), 1);
});

test("unread previews cap at 5 and truncate text to 200 chars in the context event", async (t) => {
  const { store } = fixture(t);
  const messages = [];
  for (let i = 1; i <= 7; i += 1) messages.push(msg(i, SID, "INFO", i === 1 ? "y".repeat(300) : "note " + i));
  seed(store, messages, { [SID]: 0 });

  const hookFns = await hooks(t, store);
  const result = { content: "{}" };
  await hookFns["execute.after"]({ tool: "board_post", sessionID: SID, status: "completed", result });
  assert.doesNotMatch(result.content, /unread message\(s\)/);

  const event = { sessionID: SID, system: [] };
  await hookFns["context"](event);
  const injected = event.system.map((p) => p.text).join("\n");
  assert.match(injected, /7 unread message\(s\)/);
  const rows = injected.split("\n").filter((l) => /^\d+ \| /.test(l));
  assert.equal(rows.length, 5);
  assert.ok(rows[0].includes("y".repeat(200)));
  assert.ok(!rows[0].includes("y".repeat(201)), "body must be truncated to 200 chars");
  assert.match(injected, /…2 more/);
});

test("no unread footer when everything addressed to the session is already read", async (t) => {
  const { store } = fixture(t);
  seed(store, [msg(1, SID, "INFO", "read already")], { [SID]: 1 });

  const hookFns = await hooks(t, store);
  const result = { content: "{}" };
  await hookFns["execute.after"]({ tool: "board_post", sessionID: SID, status: "completed", result });

  assert.doesNotMatch(result.content, /unread message\(s\)/);
  const event = { sessionID: SID, system: [] };
  await hookFns["context"](event);
  assert.doesNotMatch(event.system.map((p) => p.text).join("\n"), /unread message\(s\)/);
});
