import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { setupSessions } from "../index.js";

const DEPTH_MSG = "depth 2 is the limit: a worker may not spawn another orchestrator";

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "sessions-test-"));
}

function writeBind(dir, bind) {
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "bind.json"), JSON.stringify(bind), "utf8");
}

function readJson(file, fallback = null) {
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return fallback; }
}

function makeHost({ sessions = [], bindDir = null, bind = null, storage = true, onCreate, createParent = null } = {}) {
  const calls = { create: [], prompt: [], update: [], switchAgent: [], switchModel: [], move: [], synthetic: [], order: [] };
  const byId = new Map();
  for (const s of sessions) byId.set(s.id, { ...s });
  let createdSeq = 0;
  const tools = [];
  const store = new Map();

  const ctx = {
    session: {
      async get({ sessionID }) {
        return byId.has(sessionID) ? { ...byId.get(sessionID) } : null;
      },
      async list({ limit } = {}) {
        return [...byId.values()].slice(0, limit || 50).map((s) => ({ ...s }));
      },
      async create(opts) {
        calls.create.push(opts);
        const id = onCreate ? onCreate(opts) : `ses_new_${++createdSeq}`;
        const row = {
          id,
          parentID: opts.parentID ?? createParent,
          agent: opts.agent,
          title: opts.title,
          directory: opts.location && opts.location.directory,
        };
        byId.set(id, row);
        return { ...row };
      },
      async prompt(opts) {
        calls.prompt.push(opts);
        calls.order.push("prompt");
        return { ok: true };
      },
      async update(opts) {
        calls.update.push(opts);
        const row = byId.get(opts.sessionID);
        if (row) {
          if (opts.title !== undefined) row.title = opts.title;
          if (opts.agent !== undefined) row.agent = opts.agent;
          if (opts.parentID !== undefined) row.parentID = opts.parentID;
        }
      },
      async switchAgent(opts) {
        calls.switchAgent.push(opts);
        const row = byId.get(opts.sessionID);
        if (row) row.agent = opts.agent;
      },
      async switchModel(opts) {
        calls.switchModel.push(opts);
        calls.order.push("switchModel");
        const row = byId.get(opts.sessionID);
        if (row) row.model = opts.model;
      },
      async move(opts) {
        calls.move.push(opts);
        const row = byId.get(opts.sessionID);
        if (row) row.directory = opts.directory;
      },
      async synthetic(opts) {
        calls.synthetic.push(opts);
        return { ok: true };
      },
    },
    tool: {
      async transform(fn) {
        fn({ add(tool) { tools.push(tool); } });
      },
    },
  };
  if (storage) {
    ctx.storage = {
      async get(key) { return store.get(key); },
      async set(key, value) { store.set(key, value); },
    };
  }
  if (bindDir && bind) writeBind(bindDir, bind);
  return { ctx, calls, tools, byId };
}

async function boot(host, boardDir, context) {
  const plugin = await setupSessions(host.ctx, { boardDir, storage: host.ctx.storage });
  const find = (name) => host.tools.find((t) => t.name === name);
  const run = async (name, args, ctxExtra = context) => {
    const tool = find(name);
    assert.ok(tool, `tool ${name} registered`);
    return tool.execute(args, ctxExtra || {});
  };
  return { plugin, find, run, cleanup: () => plugin.cleanup() };
}

// S1: unknown id creates a child of the caller, writes the board bind, prompts once.
test("S1 session_prompt with an unknown id creates a bound child and prompts once", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
    bindDir: dir,
    bind: { ses_root: "root_1" },
  });
  const { run, plugin, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { sessionID: "ses_missing", text: "do the thing" });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(value.delivered, true);
    assert.equal(value.notified, true);
    assert.equal(value.sessionID, "ses_new_1");
    assert.equal(value.parentID, null);
    assert.equal(value.board.ok, true);

    assert.equal(host.calls.create.length, 1);
    const created = host.calls.create[0];
    assert.equal("parentID" in created, true, "parentID is always sent explicitly");
    assert.equal(created.parentID, null, "no parentID without an explicit one");
    assert.equal(host.byId.get("ses_new_1").parentID, null, "created session is top-level");
    assert.equal(host.calls.update.length, 0, "no repair needed");
    assert.equal(created.agent, "asuka");
    assert.equal(created.title, "do the thing");
    assert.ok(created.location && created.location.directory);

    assert.equal(host.calls.prompt.length, 1);
    assert.equal(host.calls.prompt[0].sessionID, "ses_new_1");
    assert.equal(host.calls.prompt[0].text, "do the thing");

    const bind = readJson(path.join(dir, "bind.json"), {});
    assert.equal(bind.ses_new_1, "root_1");

    const woke = await plugin.idle.ingest({ type: "session.idle", sessionID: "ses_new_1" });
    assert.equal(woke, true);
    assert.equal(host.calls.synthetic.length, 1);
    assert.equal(host.calls.synthetic[0].sessionID, "ses_root");
    assert.match(host.calls.synthetic[0].text, /ses_new_1 is idle/);
  } finally {
    cleanup();
  }
});

// S1b: notify:false creates the child but arms no idle watch.
test("S1b session_prompt notify:false creates without arming a watch", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
    bindDir: dir,
    bind: { ses_root: "root_1" },
  });
  const { run, plugin, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { text: "quiet child", notify: false });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(value.notified, false);
    assert.equal(plugin.idle.size(), 0);
  } finally {
    cleanup();
  }
});

// S1c: an explicit parentID still passes through to create.
test("S1c session_prompt passes an explicit parentID through", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { text: "pinned child", parentID: "ses_pinned" });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(value.parentID, "ses_pinned");
    assert.equal(host.calls.create[0].parentID, "ses_pinned");
  } finally {
    cleanup();
  }
});

// S1d: the created session inherits the caller's model before the prompt.
test("S1d session_prompt switches the new session to the caller's model", async () => {
  const dir = tempDir();
  const model = { id: "deepseek-v4.1-flash", providerID: "opencode-go", variant: "high" };
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root", model }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { text: "inherit me" });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(host.calls.switchModel.length, 1);
    assert.deepEqual(host.calls.switchModel[0], { sessionID: "ses_new_1", model });
    assert.deepEqual(host.calls.order, ["switchModel", "prompt"]);
  } finally {
    cleanup();
  }
});

// S1e: a caller without a model leaves the host default alone.
test("S1e session_prompt without a caller model does not switch model", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    await run("session_prompt", { text: "default model" });
    assert.equal(host.calls.switchModel.length, 0);
  } finally {
    cleanup();
  }
});

// S1f: creation ignores a caller-supplied agent and uses the orchestrator default.
test("S1f session_prompt creates with the orchestrator agent by default", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  const savedOnly = process.env.OPENCODE_ORCHESTRATOR_ONLY;
  const savedAgent = process.env.OPENCODE_ORCHESTRATOR_AGENT;
  try {
    delete process.env.OPENCODE_ORCHESTRATOR_ONLY;
    delete process.env.OPENCODE_ORCHESTRATOR_AGENT;
    await run("session_prompt", { text: "forced", agent: "worker" });
    assert.equal(host.calls.create[0].agent, "asuka");
  } finally {
    if (savedOnly === undefined) delete process.env.OPENCODE_ORCHESTRATOR_ONLY;
    else process.env.OPENCODE_ORCHESTRATOR_ONLY = savedOnly;
    if (savedAgent === undefined) delete process.env.OPENCODE_ORCHESTRATOR_AGENT;
    else process.env.OPENCODE_ORCHESTRATOR_AGENT = savedAgent;
    cleanup();
  }
});

// S1g: OPENCODE_ORCHESTRATOR_ONLY=0 lets the caller's agent through.
test("S1g session_prompt honours the caller agent when orchestrator-only is off", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  const savedOnly = process.env.OPENCODE_ORCHESTRATOR_ONLY;
  const savedAgent = process.env.OPENCODE_ORCHESTRATOR_AGENT;
  try {
    process.env.OPENCODE_ORCHESTRATOR_ONLY = "0";
    delete process.env.OPENCODE_ORCHESTRATOR_AGENT;
    await run("session_prompt", { text: "own agent", agent: "worker" });
    assert.equal(host.calls.create[0].agent, "worker");
  } finally {
    if (savedOnly === undefined) delete process.env.OPENCODE_ORCHESTRATOR_ONLY;
    else process.env.OPENCODE_ORCHESTRATOR_ONLY = savedOnly;
    if (savedAgent === undefined) delete process.env.OPENCODE_ORCHESTRATOR_AGENT;
    else process.env.OPENCODE_ORCHESTRATOR_AGENT = savedAgent;
    cleanup();
  }
});

// S1h: OPENCODE_ORCHESTRATOR_AGENT overrides the default agent.
test("S1h session_prompt uses OPENCODE_ORCHESTRATOR_AGENT as the default", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  const savedOnly = process.env.OPENCODE_ORCHESTRATOR_ONLY;
  const savedAgent = process.env.OPENCODE_ORCHESTRATOR_AGENT;
  try {
    delete process.env.OPENCODE_ORCHESTRATOR_ONLY;
    process.env.OPENCODE_ORCHESTRATOR_AGENT = "researcher";
    await run("session_prompt", { text: "override", agent: "worker" });
    assert.equal(host.calls.create[0].agent, "researcher");
  } finally {
    if (savedOnly === undefined) delete process.env.OPENCODE_ORCHESTRATOR_ONLY;
    else process.env.OPENCODE_ORCHESTRATOR_ONLY = savedOnly;
    if (savedAgent === undefined) delete process.env.OPENCODE_ORCHESTRATOR_AGENT;
    else process.env.OPENCODE_ORCHESTRATOR_AGENT = savedAgent;
    cleanup();
  }
});

// S1i: a host that still parents a null create is repaired via update and verified.
test("S1i session_prompt clears an injected parent via update", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root" }],
    createParent: "ses_root",
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { text: "top level", notify: false });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(host.calls.create[0].parentID, null);
    assert.deepEqual(host.calls.update, [{ sessionID: "ses_new_1", parentID: null }]);
    assert.equal(host.byId.get("ses_new_1").parentID, null, "verified parent is cleared");
  } finally {
    cleanup();
  }
});

// S1j: an absent args.directory defaults to the caller's directory, not the server cwd.
test("S1j session_prompt defaults the child directory to the caller's directory", async () => {
  const dir = tempDir();
  const callerDir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root", directory: callerDir }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { text: "caller dir", notify: false });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(host.calls.create[0].location.directory, path.resolve(callerDir));
    assert.notEqual(host.calls.create[0].location.directory, process.cwd());
  } finally {
    cleanup();
  }
});

// S1k: an explicit args.directory beats the caller's directory.
test("S1k session_prompt honours an explicit directory over the caller's", async () => {
  const dir = tempDir();
  const callerDir = tempDir();
  const explicitDir = tempDir();
  const host = makeHost({
    sessions: [{ id: "ses_root", parentID: null, agent: "asuka", title: "Root", directory: callerDir }],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { text: "explicit dir", directory: explicitDir, notify: false });
    const value = JSON.parse(out.content);
    assert.equal(value.created, true);
    assert.equal(host.calls.create[0].location.directory, path.resolve(explicitDir));
  } finally {
    cleanup();
  }
});

// S2: a known child is prompted in place; create is not called and parentID is fine.
test("S2 session_prompt on a known child does not create and does not refuse", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [
      { id: "ses_root", parentID: null, agent: "asuka", title: "Root" },
      { id: "ses_child", parentID: "ses_root", agent: "worker", title: "Child" },
    ],
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_prompt", { sessionID: "ses_child", text: "carry on" });
    const value = JSON.parse(out.content);
    assert.equal(value.created, false);
    assert.equal(value.delivered, true);
    assert.equal(value.sessionID, "ses_child");
    assert.equal(host.calls.create.length, 0);
    assert.equal(host.calls.prompt.length, 1);
    assert.equal(host.calls.prompt[0].sessionID, "ses_child");
  } finally {
    cleanup();
  }
});

// S3: promote switches agent, keeps parentID and posts one INFO.
test("S3 session_promote switches agent, keeps parentID and posts one INFO", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [
      { id: "ses_root", parentID: null, agent: "asuka", title: "Root" },
      { id: "ses_child", parentID: "ses_root", agent: "worker", title: "Child" },
    ],
    bindDir: dir,
    bind: { ses_child: "root_1" },
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "ses_root" });
  try {
    const out = await run("session_promote", { sessionID: "ses_child", agent: "asuka", title: "Promoted" });
    const value = JSON.parse(out.content);
    assert.equal(value.promoted, true);
    assert.equal(value.agent, "asuka");
    assert.equal(value.parentID, "ses_root");
    assert.equal(value.parentIDUnchanged, true);
    assert.equal(host.calls.switchAgent.length, 1);
    assert.deepEqual(host.calls.switchAgent[0], { sessionID: "ses_child", agent: "asuka" });
    assert.equal(host.byId.get("ses_child").title, "Promoted");
    assert.equal(host.byId.get("ses_child").parentID, "ses_root");

    const board = readJson(path.join(dir, "root_1.json"), null);
    assert.ok(board && Array.isArray(board.messages));
    assert.equal(board.messages.length, 1);
    assert.match(board.messages[0].body, /promoted ses_child to asuka/);

    // The promoted map is written under the plugin storage key.
    const promoted = await host.ctx.storage.get("sessions/promoted");
    assert.ok(promoted && promoted.ses_child && promoted.ses_child.agent === "asuka");
  } finally {
    cleanup();
  }
});

// S4: a caller at depth 2 cannot create a child.
test("S4 depth guard refuses create at depth 2 with the depth message", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [
      { id: "root", parentID: null, agent: "asuka" },
      { id: "asuka", parentID: "root", agent: "asuka" },
      { id: "worker", parentID: "asuka", agent: "worker" },
    ],
    bindDir: dir,
    bind: { worker: "root_1" },
  });
  const { run, cleanup } = await boot(host, dir, { sessionID: "worker" });
  try {
    const out = await run("session_prompt", { text: "spawn something" });
    const value = JSON.parse(out.content);
    assert.equal(value.error, DEPTH_MSG);
    assert.equal(host.calls.create.length, 0);
    assert.equal(host.calls.prompt.length, 0);
  } finally {
    cleanup();
  }
});

// S5: tree renders three levels in order and survives a parent cycle.
test("S5 session_list tree renders 3 levels and survives a parent cycle", async () => {
  const dir = tempDir();
  const host = makeHost({
    sessions: [
      { id: "ses_a", parentID: null, agent: "asuka", title: "Root", busy: false },
      { id: "ses_b", parentID: "ses_a", agent: "asuka", title: "Asuka", busy: true },
      { id: "ses_c", parentID: "ses_b", agent: "worker", title: "Worker" },
      { id: "ses_cyc1", parentID: "ses_cyc2", agent: "worker", title: "Cycle 1" },
      { id: "ses_cyc2", parentID: "ses_cyc1", agent: "worker", title: "Cycle 2" },
    ],
  });
  const { run, cleanup } = await boot(host, dir, {});
  try {
    const out = await run("session_list", { tree: true });
    const lines = out.content.split("\n");
    assert.match(lines[0], /^tree \d+/);

    const rowA = lines.find((l) => l.includes("ses_a"));
    const rowB = lines.find((l) => l.includes("ses_b"));
    const rowC = lines.find((l) => l.includes("ses_c"));
    assert.ok(rowA && rowB && rowC);
    assert.ok(rowA.startsWith("ses_a"), `root not at depth 0: ${rowA}`);
    assert.ok(rowB.startsWith("  ses_b"), `depth 1 indent wrong: ${rowB}`);
    assert.ok(rowC.startsWith("    ses_c"), `depth 2 indent wrong: ${rowC}`);
    assert.match(rowB, /d=1/);
    assert.match(rowC, /d=2/);
    assert.match(rowB, /busy/);
    assert.ok(lines.indexOf(rowA) < lines.indexOf(rowB));
    assert.ok(lines.indexOf(rowB) < lines.indexOf(rowC));
  } finally {
    cleanup();
  }
});

// S6: the pointer module is gone and no removed symbol survives in sessions code.
test("S6 pointer module and removed fork symbols are gone from sessions", async () => {
  const root = new URL("..", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
  const libDir = path.join(root, "lib");
  assert.equal(fs.existsSync(path.join(libDir, "pointer.js")), false);

  const removed = [
    "session" + "_fork",
    "fork" + "ViaCli",
    "PROMOTE" + "_AGENT",
    "sessions" + "/forks",
    "promote" + "_agent",
    "create" + "PointerStore",
  ];
  const files = [path.join(root, "index.js"), path.join(libDir, "board.js")];
  for (const file of files) {
    const text = fs.readFileSync(file, "utf8");
    for (const symbol of removed) {
      assert.equal(text.includes(symbol), false, `${symbol} still in ${path.basename(file)}`);
    }
  }
});
