import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { EventEmitter } from "node:events";

import { setupSessions, forkArgs, parseForkOutput, forkViaCli } from "../sessions/index.js";
import { createPointerStore, isForkTarget } from "../sessions/lib/pointer.js";
import { createBoardBridge } from "../sessions/lib/board.js";
import { summarizeMessage, renderSessionRead, snippet } from "../sessions/lib/read.js";
import { sessionMetrics } from "../sessions/lib/metrics.js";

const TOOL_NAMES = ["session_fork", "session_list", "session_metrics", "session_prompt", "session_read"];

function tmpDir(label = "sessions") {
  return fs.mkdtempSync(path.join(os.tmpdir(), `${label}-`));
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

/**
 * Fake host context. `ctx.storage` is opt-in via opts.storage.
 */
function fakeCtx({ sessions = [], messages = {}, storage, listImpl, withFork = false, forkImpl } = {}) {
  const tools = new Map();
  const hooks = new Map();
  const calls = { prompt: [], update: [], move: [], get: [], list: [] };
  const byId = new Map(sessions.map((s) => [s.id, s]));

  const session = {
    async list(query) {
      calls.list.push(query);
      if (listImpl) return listImpl(query);
      return sessions;
    },
    async get({ sessionID }) {
      calls.get.push(sessionID);
      return byId.get(sessionID) || null;
    },
    async context({ sessionID }) {
      return { messages: messages[sessionID] || [] };
    },
    async prompt(input) {
      calls.prompt.push(input);
      return { ok: true };
    },
    async synthetic(input) {
      calls.prompt.push({ synthetic: true, ...input });
      return { ok: true };
    },
    async update(input) {
      calls.update.push(input);
      return { ok: true };
    },
    async move(input) {
      calls.move.push(input);
      return { ok: true };
    },
    async hook(name, fn) {
      hooks.set(name, fn);
      return () => hooks.delete(name);
    },
  };
  if (withFork) {
    session.fork = async (input) => {
      if (forkImpl) return forkImpl(input);
      return { data: { id: "ses_forked" } };
    };
  }

  const ctx = {
    session,
    tool: {
      async transform(fn) {
        fn({
          add(tool) {
            assert.ok(tool.name, "tool needs a name");
            assert.equal(typeof tool.execute, "function");
            tools.set(tool.name, tool);
          },
        });
      },
    },
  };
  if (storage !== undefined) ctx.storage = storage;

  return { ctx, tools, hooks, calls };
}

async function boot(opts = {}) {
  const dirs = {
    board: opts.boardDir || tmpDir("board"),
    forks: opts.forksPath || path.join(tmpDir("forks"), "forks.json"),
  };
  const fake = fakeCtx(opts);
  const plugin = await setupSessions(fake.ctx, {
    boardDir: dirs.board,
    forksPath: dirs.forks,
    storage: opts.storage,
    spawnFn: opts.spawnFn,
    config: opts.config,
  });
  return { ...fake, plugin, dirs };
}

function fakeChild({ stdout = "", stderr = "", code = 0 } = {}) {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  child.kill = () => {};
  setImmediate(() => {
    if (stdout) child.stdout.emit("data", stdout);
    if (stderr) child.stderr.emit("data", stderr);
    child.emit("close", code);
  });
  return child;
}

// ── registration ────────────────────────────────────────────────────────────

test("registers the five session tools", async () => {
  const { tools, plugin } = await boot();
  assert.deepEqual([...tools.keys()].sort(), TOOL_NAMES);
  assert.deepEqual([...plugin.tools].sort(), TOOL_NAMES);
  for (const name of TOOL_NAMES) {
    assert.equal(tools.get(name).input.type, "object");
    assert.equal(typeof tools.get(name).input.properties, "object");
  }
});

test("setup returns a cleanup that clears the fork hook", async () => {
  const { hooks, plugin } = await boot();
  assert.equal(typeof hooks.get("fork"), "function");
  await plugin.cleanup();
  assert.equal(hooks.has("fork"), false);
});

// ── pointer store ───────────────────────────────────────────────────────────

test("pointer store falls back to a JSON sidecar and registers both ways", async () => {
  const file = path.join(tmpDir("ptr"), "nested", "forks.json");
  const store = createPointerStore({ file });
  assert.equal(store.mode, "file");
  await store.register("ses_old", "ses_new");

  const raw = readJson(file);
  assert.equal(raw.ses_old, "ses_new");
  assert.equal(raw.ses_new, "ses_old");

  const forward = await store.resolve("ses_old");
  assert.equal(forward.sessionID, "ses_new");
  assert.equal(forward.changed, true);
  assert.deepEqual(forward.chain, ["ses_old", "ses_new"]);

  const back = await store.resolve("ses_new");
  assert.equal(back.sessionID, "ses_new");
  assert.equal(back.changed, false);

  assert.equal(isForkTarget(await store.load(), "ses_new"), true);
  assert.equal(isForkTarget(await store.load(), "ses_old"), false);
  // atomic write leaves no temp files behind
  assert.deepEqual(fs.readdirSync(path.dirname(file)), ["forks.json"]);
});

test("pointer store prefers plugin storage when available", async () => {
  const data = new Map();
  const storage = {
    async get(key) { return data.get(key); },
    async set(key, value) { data.set(key, value); },
  };
  const file = path.join(tmpDir("ptr2"), "forks.json");
  const store = createPointerStore({ storage, file });
  await store.register("ses_a", "ses_b");
  assert.equal(store.mode, "storage");
  assert.equal(data.get("sessions/forks").ses_a, "ses_b");
  assert.equal(fs.existsSync(file), false);
  assert.equal((await store.resolve("ses_a")).sessionID, "ses_b");
});

test("pointer resolve terminates on self-loops", async () => {
  const store = createPointerStore({ file: path.join(tmpDir("ptr3"), "f.json") });
  await store.save({ ses_x: "ses_x" });
  const resolved = await store.resolve("ses_x");
  assert.deepEqual(resolved.chain, ["ses_x"]);
});

// ── session_list ────────────────────────────────────────────────────────────

test("session_list marks promoted forks and hides them from child listings", async () => {
  const sessions = [
    { id: "ses_root", title: "Root", agent: "build", time: { updated: Date.now() } },
    { id: "ses_fork", title: "Fork", agent: "build", parentID: "ses_root", time: { updated: Date.now() } },
  ];
  const { tools, plugin } = await boot({ sessions });
  await plugin.pointers.register("ses_root", "ses_fork");

  const all = await tools.get("session_list").execute({});
  const lines = all.content.split("\n");
  assert.match(lines[0], /^sessions 2/);
  assert.ok(lines.some((l) => l.includes("ses_fork") && l.includes("promoted")));
  assert.ok(lines.some((l) => l.includes("ses_root") && !l.includes("promoted")));

  const children = await tools.get("session_list").execute({ parentID: "ses_root" });
  assert.ok(!children.content.includes("ses_fork"), "fork shown as primary, not child");
  assert.match(children.content, /^sessions 0/);
});

test("session_list passes filters through and caps the limit", async () => {
  const { tools, calls } = await boot({ sessions: [] });
  await tools.get("session_list").execute({ parentID: "ses_p", limit: 999, search: "x" });
  assert.equal(calls.list[0].parentID, "ses_p");
  assert.equal(calls.list[0].limit, 50);
  assert.equal(calls.list[0].search, "x");
});

// ── session_read ────────────────────────────────────────────────────────────

function transcript(count) {
  const out = [];
  for (let i = 0; i < count; i++) {
    if (i % 2 === 0) {
      out.push({ info: { role: "assistant" }, parts: [{ type: "text", text: `reply ${i} ` + "x".repeat(200) }] });
    } else {
      out.push({
        info: { role: "assistant" },
        parts: [
          { type: "text", text: `step ${i}` },
          {
            type: "tool",
            tool: "read",
            state: { status: "completed", input: { filePath: "src/a.js" }, output: "SECRET_FILE_BODY" },
          },
          {
            type: "tool",
            tool: "write",
            state: { status: "completed", input: { filePath: "src/b.js", content: "SECRET_WRITE_BODY" }, output: "ok" },
          },
        ],
      });
    }
  }
  return out;
}

test("session_read caps messages and elides tool/file bodies by default", async () => {
  const messages = { ses_a: transcript(12) };
  const { tools } = await boot({ sessions: [{ id: "ses_a", title: "A" }], messages });

  const res = await tools.get("session_read").execute({ sessionID: "ses_a", limit: 4 });
  assert.match(res.content, /messages 12 \(showing last 4\)/);
  assert.match(res.content, /tool:read\(filePath=src\/a\.js\)/);
  assert.ok(!res.content.includes("SECRET_FILE_BODY"), "read output must never leak file bodies");
  assert.ok(!res.content.includes("SECRET_WRITE_BODY"), "write content elided");
  assert.match(res.content, /content=<\d+B>/);
  assert.equal(res.content.split("\n").filter((l) => /^\[\d+\]/.test(l)).length, 4);
});

test("session_read includes bodies only on request", async () => {
  const messages = { ses_a: transcript(4) };
  const { tools } = await boot({ sessions: [{ id: "ses_a" }], messages });
  const res = await tools.get("session_read").execute({ sessionID: "ses_a", include_body: true, limit: 4 });
  assert.ok(res.content.includes("SECRET_WRITE_BODY"));
  // read output stays elided even with include_body
  assert.ok(!res.content.includes("SECRET_FILE_BODY"));
});

test("session_read resolves fork pointers and reports the mapping", async () => {
  const { tools, plugin } = await boot({ sessions: [{ id: "ses_fork", title: "F" }], messages: { ses_fork: transcript(2) } });
  await plugin.pointers.register("ses_old", "ses_fork");
  const res = await tools.get("session_read").execute({ sessionID: "ses_old", limit: 2 });
  assert.match(res.content, /^resolved ses_old -> ses_fork/);
});

test("summarizeMessage keeps roles, snippets and tool names", () => {
  const row = summarizeMessage({
    info: { role: "assistant" },
    parts: [
      { type: "text", text: "hello   world" },
      { type: "reasoning", text: "hidden" },
      { type: "tool", tool: "bash", state: { status: "completed", input: { command: "node --test" }, output: "ok" } },
    ],
  });
  assert.equal(row.role, "assistant");
  assert.equal(row.parts[0].snippet, "hello world");
  assert.equal(row.parts[1].tool, "bash");
  assert.equal(row.parts.some((p) => p.kind === "reasoning"), false);
});

test("renderSessionRead honours the byte cap", () => {
  const long = Array.from({ length: 40 }, (_, i) => ({
    info: { role: "assistant" },
    parts: [{ type: "text", text: `line ${i} ` + "z".repeat(500) }],
  }));
  const out = renderSessionRead({ session: { id: "ses_x" }, messages: long }, { limit: 40, maxBytes: 1000 });
  assert.equal(out.stats.truncated, true);
  assert.ok(Buffer.byteLength(out.content) < 1400);
});

// ── session_metrics ─────────────────────────────────────────────────────────

test("session_metrics reads tokens, cost, time and outcome", async () => {
  const session = {
    id: "ses_m",
    title: "M",
    agent: "worker",
    outcome: "completed",
    busy: false,
    cost: 0.0123,
    tokens: { input: 100, output: 40, reasoning: 5, cache: { read: 7, write: 3 } },
    time: { created: 1000, updated: 4000, completed: 4000 },
  };
  const { tools, calls } = await boot({ sessions: [session] });
  const res = await tools.get("session_metrics").execute({ sessionID: "ses_m" });
  assert.deepEqual(calls.get, ["ses_m"]);
  assert.match(res.content, /tokens in\/out=100\/40/);
  assert.match(res.content, /outcome=completed/);
  const json = JSON.parse(res.content.slice(res.content.indexOf("{")));
  assert.equal(json.tokens.cache_read, 7);
  assert.equal(json.time.elapsed_ms, 3000);
  assert.equal(json.busy, false);
});

test("sessionMetrics handles a bare session without token fields", () => {
  const m = sessionMetrics({ id: "ses_z" });
  assert.equal(m.tokens.total, 0);
  assert.equal(m.cost, 0);
  assert.equal(m.steps, 0);
});

// ── session_prompt ──────────────────────────────────────────────────────────

test("session_prompt resolves fork pointers before prompting", async () => {
  const { tools, plugin, calls } = await boot({ sessions: [{ id: "ses_new" }] });
  await plugin.pointers.register("ses_old", "ses_new");
  const res = await tools.get("session_prompt").execute({ sessionID: "ses_old", text: "hi", delivery: "queue" });
  assert.deepEqual(calls.prompt, [{ sessionID: "ses_new", text: "hi", delivery: "queue" }]);
  assert.equal(JSON.parse(res.content).delivered, true);
  assert.equal(JSON.parse(res.content).requested, "ses_old");
});

test("session_prompt rejects empty text", async () => {
  const { tools } = await boot();
  const res = await tools.get("session_prompt").execute({ sessionID: "ses_a", text: "  " });
  assert.match(res.content, /error/);
});

// ── session_fork ────────────────────────────────────────────────────────────

test("session_fork uses ctx.session.fork when it exists", async () => {
  const { tools, plugin } = await boot({
    sessions: [{ id: "ses_src" }],
    withFork: true,
    forkImpl: (input) => ({ data: { id: `ses_child_of_${input.sessionID}` } }),
  });
  const res = await tools.get("session_fork").execute({ sessionID: "ses_src" });
  const out = JSON.parse(res.content);
  assert.equal(out.id, "ses_child_of_ses_src");
  assert.equal(out.via, "api");
  assert.equal((await plugin.pointers.resolve("ses_src")).sessionID, "ses_child_of_ses_src");
});

test("session_fork falls back to the CLI and parses data.id", async () => {
  const spawns = [];
  const spawnFn = (cmd, args, opts) => {
    spawns.push({ cmd, args, opts });
    return fakeChild({ stdout: JSON.stringify({ data: { id: "ses_cli_fork" } }) });
  };
  const { tools, plugin } = await boot({ sessions: [{ id: "ses_src" }], spawnFn });
  const res = await tools.get("session_fork").execute({ sessionID: "ses_src" });
  const out = JSON.parse(res.content);
  assert.equal(out.via, "cli");
  assert.equal(out.id, "ses_cli_fork");
  assert.equal(spawns.length, 1);
  // Windows resolves a shim through cmd.exe; argv stays separate after any prefix.
  assert.deepEqual(spawns[0].args.slice(-5), [
    "api",
    "post",
    "/api/session/ses_src/fork",
    "--data",
    '{"before":null}',
  ]);
  assert.equal(spawns[0].opts.shell, false);
  assert.equal((await plugin.pointers.resolve("ses_src")).sessionID, "ses_cli_fork");
});

test("session_fork passes before through and fails cleanly on CLI error", async () => {
  assert.deepEqual(forkArgs("ses_a", "msg-9"), [
    "api", "post", "/api/session/ses_a/fork", "--data", '{"before":"msg-9"}',
  ]);
  assert.equal(parseForkOutput('noise {"data":{"id":"ses_q"}} tail'), "ses_q");
  assert.equal(parseForkOutput("nope"), null);

  const { tools } = await boot({
    sessions: [{ id: "ses_src" }],
    spawnFn: () => fakeChild({ code: 1, stderr: "boom" }),
  });
  const res = await tools.get("session_fork").execute({ sessionID: "ses_src" });
  assert.match(res.content, /fork failed/);
  assert.match(res.content, /boom/);
});

test("forkViaCli rejects when the child emits an error", async () => {
  const spawnFn = () => {
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    setImmediate(() => child.emit("error", new Error("ENOENT")));
    return child;
  };
  await assert.rejects(() => forkViaCli("ses_a", null, { spawnFn }), /ENOENT/);
});

// ── promotion + board re-bind ───────────────────────────────────────────────

function boardFixture(dir, { source = "ses_src", root = "swarm-build" } = {}) {
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "bind.json"), JSON.stringify({ [source]: root }), "utf8");
  fs.writeFileSync(path.join(dir, "bind-ts.json"), JSON.stringify({ [source]: 1000 }), "utf8");
  fs.writeFileSync(path.join(dir, `${root}.json`), JSON.stringify({
    root,
    next_seq: 5,
    messages: [],
    participants: [source],
    dedupe: {},
  }), "utf8");
  fs.mkdirSync(path.join(dir, `${root}.cursors`), { recursive: true });
  fs.writeFileSync(
    path.join(dir, `${root}.cursors`, `${source}.json`),
    JSON.stringify({ lastSeq: 4, lastMentionSeq: 2 }),
    "utf8",
  );
  fs.mkdirSync(path.join(dir, `${root}.acks`), { recursive: true });
  fs.writeFileSync(path.join(dir, `${root}.acks`, `${source}.json`), JSON.stringify({ ackSeq: 4 }), "utf8");
  fs.writeFileSync(path.join(dir, `${root}.tasks.json`), JSON.stringify({
    root,
    next_task: 2,
    tasks: {
      "t-1": { id: "t-1", status: "running", session_id: source, title: "lane" },
      "t-2": { id: "t-2", status: "queued", session_id: null, title: "other" },
    },
    order: ["t-1", "t-2"],
  }), "utf8");
}

test("promotion re-binds bind, cursor, ack, task and posts INFO", async () => {
  const boardDir = tmpDir("boardfix");
  boardFixture(boardDir);
  const { tools } = await boot({
    sessions: [{ id: "ses_src" }],
    boardDir,
    withFork: true,
    forkImpl: () => ({ id: "ses_new" }),
  });

  const res = await tools.get("session_fork").execute({
    sessionID: "ses_src",
    promote: true,
    title: "Promoted lane",
    directory: boardDir,
  });
  const out = JSON.parse(res.content);
  assert.equal(out.promotion.rebind.ok, true);
  assert.equal(out.promotion.updated, true);
  assert.equal(out.promotion.moved, true);
  assert.equal(out.promotion.agent, "build");

  const bind = readJson(path.join(boardDir, "bind.json"));
  assert.equal(bind.ses_new, "swarm-build");
  assert.equal(bind.aliases.ses_src, "ses_new");

  const bindTs = readJson(path.join(boardDir, "bind-ts.json"));
  assert.ok(bindTs.ses_new > 1000);

  const cursor = readJson(path.join(boardDir, "swarm-build.cursors", "ses_new.json"));
  assert.equal(cursor.lastSeq, 4);
  assert.equal(cursor.lastMentionSeq, 2);
  const ack = readJson(path.join(boardDir, "swarm-build.acks", "ses_new.json"));
  assert.equal(ack.ackSeq, 4);

  const tasks = readJson(path.join(boardDir, "swarm-build.tasks.json"));
  assert.equal(tasks.tasks["t-1"].session_id, "ses_new");
  assert.deepEqual(tasks.tasks["t-1"].previous_session_ids, ["ses_src"]);
  assert.equal(tasks.tasks["t-2"].session_id, null);

  const board = readJson(path.join(boardDir, "swarm-build.json"));
  assert.equal(board.next_seq, 6);
  assert.equal(board.messages.length, 1);
  const msg = board.messages[0];
  assert.equal(msg.type, "INFO");
  assert.equal(msg.to, "ALL");
  assert.equal(msg.from, "ses_new");
  assert.match(msg.body, /^\[t-1\] session promoted to ses_new$/);
  assert.equal(msg.task_id, "t-1");
  assert.equal(board.participants.includes("ses_new"), true);
});

test("promotion without a board bind is a fork-only no-op rebind", async () => {
  const { tools } = await boot({ sessions: [{ id: "ses_src" }], withFork: true });
  const res = await tools.get("session_fork").execute({ sessionID: "ses_src", promote: true });
  const out = JSON.parse(res.content);
  assert.equal(out.promotion.rebind.ok, false);
  assert.match(out.promotion.rebind.reason, /not bound/);
});

test("fork hook registers the pointer and re-binds a bound source", async () => {
  const boardDir = tmpDir("boardhook");
  boardFixture(boardDir);
  // The host hook reports the NEW session; its parent is the source.
  const { hooks, plugin } = await boot({
    sessions: [{ id: "ses_late", parentID: "ses_src" }],
    boardDir,
  });
  await hooks.get("fork")({ sessionID: "ses_late" });

  assert.equal((await plugin.pointers.resolve("ses_src")).sessionID, "ses_late");
  const bind = readJson(path.join(boardDir, "bind.json"));
  assert.equal(bind.ses_late, "swarm-build");
  const board = readJson(path.join(boardDir, "swarm-build.json"));
  assert.equal(board.messages.at(-1).from, "ses_late");

  // duplicate events do not double-post
  await hooks.get("fork")({ sessionID: "ses_late" });
  assert.equal(readJson(path.join(boardDir, "swarm-build.json")).messages.length, 1);
});

test("board bridge is atomic and tolerates a stale lock", async () => {
  const dir = tmpDir("bridgelock");
  fs.mkdirSync(path.join(dir, "swarm-build.lock"), { recursive: true });
  const old = new Date(Date.now() - 60_000);
  fs.utimesSync(path.join(dir, "swarm-build.lock"), old, old);
  const bridge = createBoardBridge({ dir, now: () => 5000 });
  const posted = bridge.postInfo("swarm-build", "ses_a", "hello");
  assert.equal(posted.ok, true);
  assert.equal(posted.message.seq, 1);
  assert.equal(fs.existsSync(path.join(dir, "swarm-build.lock")), false);
  assert.deepEqual(fs.readdirSync(dir), ["swarm-build.json"]);
});

test("snippet clamps whitespace and length", () => {
  assert.equal(snippet("a\n\n b   c"), "a b c");
  assert.equal(snippet("abcdef", 4), "abc…");
});
