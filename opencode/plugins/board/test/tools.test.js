import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { registerTools, worktreePermissions, autoAttachSession } from "../src/tools.js";
import { createStatusGate } from "../src/gates/status-gate.js";

test("worktreePermissions has no blanket edit/write/patch deny", () => {
  for (const mode of ["git", "direct", "shadow"]) {
    const rules = worktreePermissions("/repo", mode, []);
    for (const action of ["edit", "write", "patch"]) {
      assert.ok(
        !rules.some((r) => r.action === action && r.resource === "*" && r.effect === "deny"),
        `${mode}: blanket ${action} deny must be gone`,
      );
    }
  }
  const read = worktreePermissions("/repo", "read", []);
  assert.ok(read.some((r) => r.action === "edit" && r.resource === "*" && r.effect === "deny"));
  const direct = worktreePermissions("/repo", "direct", ["src/a.js"]);
  assert.ok(direct.some((r) => r.action === "edit" && r.resource === "/repo/src/a.js" && r.effect === "allow"));
  const subDefault = worktreePermissions("/repo", "git", []).find((r) => r.action === "subagent");
  assert.equal(subDefault, undefined, "no board-level subagent rule; agent permissions decide");
});

test("board_task_create persists brief_text and rejects absolute/traversal briefs", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-brief-"));
  const tasksById = new Map();
  let seq = 0;
  const tasks = {
    async create(root, o) {
      const id = `t${++seq}`;
      const task = { id, header: `[${id};wt-${id}]`, status: "ready", brief: o.brief || "", worktree: null };
      tasksById.set(id, task);
      return task;
    },
    async setBrief(root, id, brief) {
      tasksById.get(id).brief = brief;
      return tasksById.get(id);
    },
    get(root, id) {
      return tasksById.get(id) || null;
    },
    list() {
      return [...tasksById.values()];
    },
  };
  const store = {
    dir,
    async withLock(_root, fn) {
      return fn();
    },
    readBoard: () => ({ messages: [], next_seq: 1, participants: [], dedupe: {} }),
    writeBoard() {},
    boardPath: (name) => path.join(dir, "board", `${name}.json`),
    readJson: () => ({}),
    writeJsonAtomic() {},
    isCallerAuthorized: () => true,
  };
  const tools = new Map();
  registerTools({ add: (def) => tools.set(def.name, def) }, {
    ctx: { session: { get: async () => ({}) } },
    store,
    tasks,
    config: { canonical_dir: dir },
  });
  const create = tools.get("board_task_create");

  const ok = await create.execute(
    { title: "T", brief: "briefs/t1.md", brief_text: "# hello" },
    { sessionID: "testsession" },
  );
  const abs1 = path.join(dir, "briefs", "testsession", "t1.md");
  assert.equal(JSON.parse(ok.content).brief, abs1);
  assert.equal(fs.readFileSync(abs1, "utf8"), "# hello");
  assert.equal(tasksById.get("t1").brief, abs1);

  const abs = await create.execute(
    { title: "T2", brief: path.join(dir, "nope.md"), brief_text: "# hi" },
    { sessionID: "testsession" },
  );
  const abs2 = JSON.parse(abs.content).brief;
  assert.equal(abs2, path.join(dir, "briefs", "testsession", "t2.md"));
  assert.equal(fs.readFileSync(abs2, "utf8"), "# hi");
  assert.equal(fs.existsSync(path.join(dir, "nope.md")), false);
});

function fakePostStore(dir, board) {
  return {
    dir,
    async withLock(_root, fn) {
      return fn();
    },
    readBoard: () => board,
    writeBoard() {},
    boardPath: (name) => path.join(dir, "board", `${name}.json`),
    readJson: () => ({}),
    writeJsonAtomic() {},
    isCallerAuthorized: () => true,
  };
}

function postTools(store, config, wake) {
  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store,
      tasks: { list: () => [], get: () => null, addPost: async () => {} },
      config,
      wake,
    },
  );
  return tools;
}

test("board_post rate-limits a sender and returns normal error JSON", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-rate-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const tools = postTools(fakePostStore(dir, board), { rate_limit_per_min: 6, rate_limit_burst: 3 });
  const post = tools.get("board_post");

  for (let i = 0; i < 3; i += 1) {
    const res = await post.execute(
      { to: "ALL", type: "INFO", body: `note ${i}` },
      { sessionID: "rate-session", messageID: `m${i}` },
    );
    assert.equal(JSON.parse(res.content).error, undefined, `post ${i} should succeed`);
  }

  const limited = await post.execute(
    { to: "ALL", type: "INFO", body: "note 3" },
    { sessionID: "rate-session", messageID: "m3" },
  );
  const parsed = JSON.parse(limited.content);
  assert.equal(parsed.error, "Conflict");
  assert.match(parsed.message, /Rate limit exceeded/);
  assert.equal(board.messages.length, 3);
});

function fakeAttachDeps(dir, { task, board }) {
  let current = { ...task };
  const calls = { move: 0, update: 0, seed: 0 };
  const tasks = {
    get: () => current,
    list: () => [current],
    async claim() {
      return current;
    },
    async bindSession(_root, _id, sessionID) {
      current = { ...current, session_id: sessionID };
      return current;
    },
    async attach(_root, _id, sessionID) {
      current = { ...current, session_id: sessionID, attached: true, status: "running" };
      return current;
    },
    addPost: async () => {},
  };
  const ctx = {
    session: {
      get: async () => ({ directory: dir }),
      move: async () => {
        calls.move += 1;
      },
      update: async () => {
        calls.update += 1;
      },
    },
  };
  return {
    deps: {
      ctx,
      store: fakePostStore(dir, board),
      tasks,
      config: { canonical_dir: dir },
      liveness: {
        seed: () => {
          calls.seed += 1;
        },
      },
    },
    calls,
    setTask: (next) => {
      current = { ...next };
    },
  };
}

test("autoAttachSession no-ops when the task is already attached", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-attach-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const h = fakeAttachDeps(dir, {
    board,
    task: {
      id: "t1",
      header: "[t1;wt-t1]",
      status: "running",
      attached: true,
      session_id: "ses_a",
      workspace: "direct",
      worktree: { id: "wt-t1", path: dir },
    },
  });
  const res = await autoAttachSession(h.deps, { root: "root", taskId: "t1", sessionID: "ses_a" });
  assert.equal(res.ok, true);
  assert.equal(res.already, true);
  assert.equal(h.calls.move, 0);
  assert.equal(h.calls.update, 0);
  assert.equal(board.messages.length, 0);
});

test("autoAttachSession refuses the board root session without side effects", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-root-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const h = fakeAttachDeps(dir, {
    board,
    task: {
      id: "t1",
      header: "[t1;wt-t1]",
      status: "ready",
      attached: false,
      session_id: null,
      workspace: "direct",
      worktree: { id: "wt-t1", path: dir },
    },
  });
  const res = await autoAttachSession(h.deps, { root: "root", taskId: "t1", sessionID: "root" });
  assert.equal(res.ok, false);
  assert.equal(
    res.error,
    "refusing to attach the board root session: attaching would apply worktree permissions to the router. Dispatch a worker session instead.",
  );
  assert.equal(h.calls.update, 0);
  assert.equal(h.calls.move, 0);
  assert.equal(h.calls.seed, 0);
  assert.equal(board.messages.length, 0);
});

test("autoAttachSession posts one ACK and never duplicates it", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-ack-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const task = {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "ready",
    attached: false,
    session_id: null,
    workspace: "direct",
    worktree: { id: "wt-t1", path: dir },
  };
  const h = fakeAttachDeps(dir, { board, task });

  const first = await autoAttachSession(h.deps, { root: "root", taskId: "t1", sessionID: "ses_a" });
  assert.equal(first.ok, true);
  assert.equal(first.ackPosted, true);
  assert.equal(board.messages.length, 1);
  assert.equal(board.messages[0].type, "INFO");
  assert.match(board.messages[0].body, /^\[t1;wt-t1\] ACK: brief received$/);

  // Same session, task re-marked unattached: attach runs again, ACK must not.
  h.setTask({ ...task, session_id: "ses_a", attached: false });
  const second = await autoAttachSession(h.deps, { root: "root", taskId: "t1", sessionID: "ses_a" });
  assert.equal(second.ok, true);
  assert.equal(second.ackPosted, false);
  assert.equal(board.messages.length, 1);
});

test("autoAttachSession links the session even when session.update throws", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-update-throw-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const h = fakeAttachDeps(dir, {
    board,
    task: {
      id: "t1",
      header: "[t1;wt-t1]",
      status: "ready",
      attached: false,
      session_id: null,
      workspace: "direct",
      worktree: { id: "wt-t1", path: dir },
    },
  });
  h.deps.ctx.session.update = async () => {
    throw new Error("update denied");
  };
  const res = await autoAttachSession(h.deps, { root: "root", taskId: "t1", sessionID: "ses_child" });
  assert.equal(res.ok, false);
  assert.equal(res.linked, true);
  assert.match(res.error, /update denied/);
  assert.equal(res.task.session_id, "ses_child");
  assert.equal(h.deps.tasks.get("root", "t1").session_id, "ses_child");
});

test("autoAttachSession links the session even when claim throws", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-claim-throw-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const h = fakeAttachDeps(dir, {
    board,
    task: {
      id: "t1",
      header: "[t1;wt-t1]",
      status: "ready",
      attached: false,
      session_id: null,
      workspace: "direct",
      worktree: { id: "wt-t1", path: dir },
    },
  });
  h.deps.tasks.claim = async () => {
    throw new Error("claim denied");
  };
  const res = await autoAttachSession(h.deps, { root: "root", taskId: "t1", sessionID: "ses_child" });
  assert.equal(res.ok, false);
  assert.equal(res.linked, true);
  assert.match(res.error, /claim denied/);
  assert.equal(h.deps.tasks.get("root", "t1").session_id, "ses_child");
});

test("board_post wakes a direct ASK target but not ALL", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-wake-"));
  const board = { messages: [], next_seq: 1, participants: ["ses_target"], dedupe: {} };
  const woken = [];
  const tasks = {
    list: () => [],
    get: () => null,
    addPost: async () => {},
  };
  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store: fakePostStore(dir, board),
      tasks,
      config: { rate_limit_per_min: 0 },
      wake: async (to, text) => woken.push([to, text]),
    },
  );
  const post = tools.get("board_post");

  await post.execute({ to: "ALL", type: "ASK", body: "anyone?" }, { sessionID: "s1", messageID: "a1" });
  assert.deepEqual(woken, []);

  await post.execute(
    { to: "ses_target", type: "ASK", body: "you?" },
    { sessionID: "s1", messageID: "a2" },
  );
  assert.deepEqual(woken, [["ses_target", "[board] direct ASK for your task"]]);
});

test("real board_post to ALL with no task_id resets the status gate", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-post-gate-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  let current = {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "running",
    session_id: "ses_worker",
    last_post_at: 0,
    started_at: 2000,
    created_at: 1000,
    worktree: null,
  };
  const posts = [];
  const tasks = {
    list: () => [current],
    get: () => current,
    async addPost(_root, id, opts = {}) {
      posts.push([id, opts]);
      current = { ...current, last_post_at: Number.isFinite(opts.at) ? opts.at : Date.now() };
      return current;
    },
    async transition() {
      return current;
    },
  };
  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store: fakePostStore(dir, board),
      tasks,
      config: { rate_limit_per_min: 0 },
    },
  );
  const post = tools.get("board_post");
  const gate = createStatusGate({
    config: {
      cadence_every_calls: 2,
      cadence_every_ms: 0,
      cadence_block_calls: 2,
      cadence_block_ms: 0,
      cadence_repeat_ms: 60000,
    },
    log: () => {},
  });

  gate.afterTool({ sessionID: "ses_worker", tool: "shell", status: "completed" }, current);
  gate.afterTool({ sessionID: "ses_worker", tool: "shell", status: "completed" }, current);
  assert.equal(
    gate.beforeTool({ sessionID: "ses_worker", tool: "edit", input: {} }, current).block,
    true,
  );

  const res = await post.execute(
    { to: "ALL", type: "INFO", body: "[t1;wt-t1] STATUS: done=1 next=2 blocker=none" },
    { sessionID: "ses_worker", messageID: "status-1" },
  );
  assert.equal(JSON.parse(res.content).error, undefined);
  // No explicit task_id: the board inferred the caller's task from the session.
  assert.deepEqual(
    posts.map(([id]) => id),
    ["t1"],
  );
  assert.ok(current.last_post_at > 0);

  // Feeding the real post result to the gate resets the count and lifts the block.
  const nudge = gate.afterTool(
    { sessionID: "ses_worker", tool: "board_post", status: "completed" },
    tasks.list()[0],
  );
  assert.equal(nudge, false);
  assert.equal(gate._state.get("ses_worker").calls, 0);
  assert.equal(
    gate.beforeTool({ sessionID: "ses_worker", tool: "edit", input: {} }, tasks.list()[0]),
    undefined,
  );
});

test("board_post bookkeeping runs outside the store lock (no nested-lock swallow)", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-nested-lock-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  let current = {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "running",
    session_id: "ses_worker",
    last_post_at: 0,
    started_at: 2000,
    created_at: 1000,
    worktree: null,
  };

  // A fake store that fails loudly on re-entrant locking, like the real
  // mkdir mutex: the board lock must be released before tasks._mutate locks.
  let held = false;
  const store = {
    dir,
    async withLock(_root, fn) {
      if (held) throw new Error("nested lock");
      held = true;
      try {
        return await fn();
      } finally {
        held = false;
      }
    },
    readBoard: () => board,
    writeBoard() {},
    boardPath: (name) => path.join(dir, "board", `${name}.json`),
    readJson: () => ({}),
    writeJsonAtomic() {},
    isCallerAuthorized: () => true,
  };
  const tasks = {
    list: () => [current],
    get: () => current,
    // Mimics tasks._mutate: takes the same store lock.
    async addPost(_root, id, opts = {}) {
      return store.withLock(_root, async () => {
        current = { ...current, last_post_at: Number.isFinite(opts.at) ? opts.at : Date.now() };
        return current;
      });
    },
    async transition() {
      return current;
    },
  };
  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    { ctx: { session: { get: async () => ({}) } }, store, tasks, config: { rate_limit_per_min: 0 } },
  );
  const post = tools.get("board_post");

  const res = await post.execute(
    { to: "ALL", type: "INFO", task_id: "t1", body: "[t1;wt-t1] STATUS: done=1 next=2 blocker=none" },
    { sessionID: "ses_worker", messageID: "nested-1" },
  );
  assert.equal(JSON.parse(res.content).error, undefined);
  assert.equal(board.messages.length, 1);
  assert.ok(current.last_post_at > 0, "last_post_at must advance after the post");
});

test("board_post accepts a 20k-character body and board_read returns it whole", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-bigbody-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const tools = postTools(fakePostStore(dir, board), { rate_limit_per_min: 0 });
  const post = tools.get("board_post");
  const read = tools.get("board_read");

  const body = "x".repeat(20000);
  const res = await post.execute({ to: "ALL", type: "INFO", body }, { sessionID: "ses_big", messageID: "big-1" });
  assert.equal(JSON.parse(res.content).error, undefined);
  assert.equal(board.messages.length, 1);
  assert.equal(board.messages[0].body.length, 20000);

  const got = JSON.parse((await read.execute({}, { sessionID: "ses_big" })).content);
  assert.equal(got.messages.length, 1);
  assert.equal(got.messages[0].body, body);
});

function wakePostDeps(dir, board, task, wake) {
  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store: fakePostStore(dir, board),
      // list() drives caller-task lookup; get() drives target-task resolution.
      tasks: { list: () => (task ? [task] : []), get: () => task, addPost: async () => {} },
      config: { rate_limit_per_min: 0 },
      wake,
    },
  );
  return tools;
}

test("board_post to an unbound task still posts and reports wake unbound", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-unbound-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const wakes = [];
  const task = { id: "t1", header: "[t1;wt-t1]", status: "ready", session_id: null };
  const tools = wakePostDeps(dir, board, task, async (to, text) => wakes.push([to, text]));
  const post = tools.get("board_post");

  const res = await post.execute(
    { to: "t1", type: "ASK", body: "[t1;wt-t1] ASK: are you there?" },
    { sessionID: "ses_sender", messageID: "u1" },
  );
  const parsed = JSON.parse(res.content);
  assert.equal(parsed.error, undefined, "an unbound target must not block the post");
  assert.equal(board.messages.length, 1, "the message is stored");
  assert.deepEqual(parsed.wake, { ok: false, reason: "unbound" });
  assert.deepEqual(wakes, [], "wake is not called for an unbound target");
});

test("board_post to a bound task calls wake once and reports sent", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-bound-"));
  const board = { messages: [], next_seq: 1, participants: ["ses_bound"], dedupe: {} };
  const wakes = [];
  const task = { id: "t1", header: "[t1;wt-t1]", status: "running", session_id: "ses_bound" };
  const tools = wakePostDeps(dir, board, task, async (to, text) => wakes.push([to, text]));
  const post = tools.get("board_post");

  const res = await post.execute(
    { to: "t1", type: "ASK", body: "[t1;wt-t1] ASK: sync?" },
    { sessionID: "ses_sender", messageID: "b1" },
  );
  const parsed = JSON.parse(res.content);
  assert.equal(parsed.error, undefined);
  assert.deepEqual(parsed.wake, { ok: true, reason: "sent" });
  assert.equal(wakes.length, 1, "wake is called exactly once");
  assert.equal(wakes[0][0], "ses_bound");
});

test("board_post runs the wake after the store lock is released", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-wake-lock-"));
  const board = { messages: [], next_seq: 1, participants: ["ses_bound"], dedupe: {} };
  let depth = 0;
  const wakeDepths = [];
  const store = {
    dir,
    async withLock(_root, fn) {
      depth += 1;
      try {
        return await fn();
      } finally {
        depth -= 1;
      }
    },
    readBoard: () => board,
    writeBoard() {},
    boardPath: (name) => path.join(dir, "board", `${name}.json`),
    readJson: () => ({}),
    writeJsonAtomic() {},
    isCallerAuthorized: () => true,
  };
  const task = { id: "t1", header: "[t1;wt-t1]", status: "running", session_id: "ses_bound" };
  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store,
      tasks: { list: () => [task], get: () => task, addPost: async () => {} },
      config: { rate_limit_per_min: 0 },
      wake: async () => wakeDepths.push(depth),
    },
  );
  const post = tools.get("board_post");

  const res = await post.execute(
    { to: "t1", type: "ASK", body: "[t1;wt-t1] ASK: ping" },
    { sessionID: "ses_sender", messageID: "l1" },
  );
  assert.equal(JSON.parse(res.content).error, undefined);
  assert.equal(wakeDepths.length, 1);
  assert.equal(wakeDepths[0], 0, "wake must run with the store lock released");
});

function reviewAttachDeps(dir, task) {
  const state = { task: { ...task }, updates: [] };
  const bind = { ses_rev: "root1" };
  const store = {
    dir,
    async withLock(_root, fn) {
      return fn();
    },
    boardPath: (name) => path.join(dir, "board", `${name}.json`),
    readBoard: () => ({ messages: [], next_seq: 1, participants: [], dedupe: {} }),
    writeBoard() {},
    readJson: () => bind,
    writeJsonAtomic(_p, next) {
      Object.assign(bind, next);
    },
    isCallerAuthorized: () => false,
  };
  const tasks = {
    get: () => state.task,
    list: () => [state.task],
    bindSession: async (_root, _id, sessionID) => {
      state.task = { ...state.task, session_id: sessionID };
      return state.task;
    },
    claim: async () => state.task,
    attach: async (_root, _id, sessionID) => {
      state.task = { ...state.task, session_id: sessionID, attached: true, status: "running" };
      return state.task;
    },
    transition: (_root, _id, status, patch) => {
      state.task = { ...state.task, ...patch, status };
      return state.task;
    },
    addPost: async () => {},
  };
  const ctx = {
    session: {
      get: async () => ({ directory: dir }),
      move: async () => {},
      update: async (arg) => state.updates.push(arg),
    },
  };
  const tools = new Map();
  registerTools({ add: (def) => tools.set(def.name, def) }, {
    ctx,
    store,
    tasks,
    config: { canonical_dir: dir, review_timeout_ms: 5000 },
    liveness: { seed() {} },
  });
  return { tools, state };
}

function reviewTask(over = {}) {
  return {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "review",
    review_state: "requested",
    review_round: 1,
    reviewer_session_id: null,
    reviewer_session_ids: [],
    session_id: "ses_worker",
    attached: true,
    workspace: "direct",
    worktree: { id: "wt-t1", path: "C:/wt" },
    ...over,
  };
}

test("board_task_attach role=reviewer seats a reviewer on a review task", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-rev-"));
  const h = reviewAttachDeps(dir, reviewTask());
  const res = await h.tools.get("board_task_attach").execute(
    { header: "[t1;wt-t1]", role: "reviewer" },
    { sessionID: "ses_rev" },
  );
  const out = JSON.parse(res.content);
  assert.equal(out.error, undefined);
  assert.equal(out.role, "reviewer");
  assert.equal(out.status, "review");
  assert.equal(h.state.task.reviewer_session_id, "ses_rev");
  assert.deepEqual(h.state.task.reviewer_session_ids, ["ses_rev"]);
  assert.equal(h.state.task.session_id, "ses_worker", "worker session is untouched");
});

test("board_task_attach role=reviewer refuses a running task with a clear error", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-rev-refuse-"));
  const h = reviewAttachDeps(dir, reviewTask({ status: "running" }));
  const res = await h.tools.get("board_task_attach").execute(
    { header: "[t1;wt-t1]", role: "reviewer" },
    { sessionID: "ses_rev" },
  );
  const out = JSON.parse(res.content);
  assert.equal(out.error, "Conflict");
  assert.equal(out.message, "reviewer seat requires status review (got running)");
  assert.equal(h.state.task.reviewer_session_id, null);
});

test("board_task_attach default role still takes the worker path", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-worker-"));
  const board = { messages: [], next_seq: 1, participants: [], dedupe: {} };
  const h = fakeAttachDeps(dir, {
    board,
    task: {
      id: "t1",
      header: "[t1;wt-t1]",
      status: "ready",
      attached: false,
      session_id: null,
      workspace: "direct",
      worktree: { id: "wt-t1", path: dir },
    },
  });
  h.deps.store.readJson = () => ({ ses_worker: "root1" });
  const tools = new Map();
  registerTools({ add: (def) => tools.set(def.name, def) }, h.deps);
  const res = await tools.get("board_task_attach").execute(
    { header: "[t1;wt-t1]" },
    { sessionID: "ses_worker" },
  );
  const out = JSON.parse(res.content);
  assert.equal(out.error, undefined);
  assert.equal(out.role, undefined, "default role must not take the reviewer seat");
  assert.equal(out.status, "running");
  assert.equal(h.deps.tasks.get("root1", "t1").session_id, "ses_worker");
});


