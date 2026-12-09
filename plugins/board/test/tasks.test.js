import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";
import { taskCreateTool, taskVerdictTool, hooksStale, HOOKS_STALE_WARNING } from "../src/tools/tasks.js";
import { markLoaded } from "../src/load-state.js";
import { sanitize } from "../src/ids.js";

const ROOT = "swarm-tasks-attach";

function fixture(t, maxWorkers = 3) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-tasks-attach-"));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: { max_workers: maxWorkers } });
  return { store, tasks };
}

test("attach for the already-bound session sets attached", async (t) => {
  const { tasks } = fixture(t);
  const created = await tasks.create(ROOT, { title: "attach-same" });

  await tasks.admit(ROOT, created.header, ROOT);
  const bound = await tasks.bindSession(ROOT, created.id, "ses-same");
  assert.equal(bound.attached, false, "bindSession alone does not attach");

  const attached = await tasks.attach(ROOT, created.id, "ses-same");
  assert.equal(attached.attached, true, "same-session attach marks attached");
  assert.equal(attached.session_id, "ses-same");
});

test("hooksStale compares mtime to load time", () => {
  assert.equal(hooksStale(10_000, 5_000), true, "newer file is stale");
  assert.equal(hooksStale(5_000, 5_000), false, "same instant is fresh");
  assert.equal(hooksStale(5_500, 5_000), false, "within the 1s grace is fresh");
  assert.equal(hooksStale(NaN, 5_000), false, "missing mtime is not stale");
});

test("board_task_create warns while hooks.js is newer than the loaded module", async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-stale-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  let seq = 0;
  const tasks = {
    async create(_root, o) {
      const id = `t${++seq}`;
      return { id, header: `[${id};wt-${id}]`, status: "ready", brief: o.brief || "", worktree: null };
    },
    get: () => null,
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
  const tool = taskCreateTool(
    { ctx: { session: { get: async () => ({}) } }, store, tasks, config: {} },
    { max_attempts: 3 },
  );

  // loadedAt is still 0 here: every real mtime is "newer", i.e. stale.
  const stale = JSON.parse((await tool.execute({ title: "s" }, { sessionID: "testsession" })).content);
  assert.equal(stale.hooks_stale, true);
  assert.equal(stale.warning, HOOKS_STALE_WARNING);

  // Simulate the plugin load that follows registerHooks.
  markLoaded();
  const fresh = JSON.parse((await tool.execute({ title: "f" }, { sessionID: "testsession" })).content);
  assert.equal(fresh.hooks_stale, undefined);
  assert.equal(fresh.warning, undefined);
});

test("descendant-aware admission: P->A->5 children fills P's tree", async (t) => {
  // P is the root session; A and Q are bound participants.
  const R = "sesP";
  const { store, tasks } = fixture(t, 5);
  store.writeBind({ [sanitize("sesQ")]: R });

  // P dispatches A, then A runs as its own session.
  const a = await tasks.create(R, { title: "A" });
  assert.equal((await tasks.admit(R, a.header, "sesP")).ok, true);
  await tasks.bindSession(R, a.id, "sesA");

  // A dispatches 5 children of its own.
  for (let i = 0; i < 5; i += 1) {
    const kid = await tasks.create(R, { title: `k${i}`, parent_task_id: a.id });
    assert.equal((await tasks.admit(R, kid.header, "sesA")).ok, true, `child ${i} admitted`);
  }

  // P's subtree now holds A + 5 grandchildren = 6, so a 6th under A is refused.
  const sixth = await tasks.create(R, { title: "k6", parent_task_id: a.id });
  const refused = await tasks.admit(R, sixth.header, "sesA");
  assert.equal(refused.ok, false);
  assert.match(refused.reason, /worker slots are full, wait for a RESULT/);

  // Transitive count: P's own admission sees the grandchildren via sesA.
  const p6 = await tasks.create(R, { title: "p6", parent_task_id: a.id });
  const pRefused = await tasks.admit(R, p6.header, "sesP");
  assert.equal(pRefused.ok, false, "P's tree is full through descendants");
  assert.match(pRefused.reason, /worker slots are full, wait for a RESULT/);

  // An unrelated caller Q is unaffected.
  const q = await tasks.create(R, { title: "q" });
  assert.equal((await tasks.admit(R, q.header, "sesQ")).ok, true);
});

test("create persists parent_task_id for any task", async (t) => {
  const { store, tasks } = fixture(t);
  const rootTask = await tasks.create(ROOT, { title: "root" });

  const child = await tasks.create(ROOT, { title: "child", parent_task_id: rootTask.id });
  assert.equal(child.parent_task_id, rootTask.id);

  const state = store.readTasks(ROOT);
  assert.equal(state.tasks[child.id].parent_task_id, rootTask.id);
});

const REVIEW_FIELDS = [
  "review_state",
  "reviewer_session_id",
  "reviewer_session_ids",
  "review_requested_at",
  "review_started_at",
  "review_round",
  "review_deadline_at",
  "review_mode",
];

test("create seeds the review model fields", async (t) => {
  const { tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "model-defaults" });

  assert.equal(task.review_state, "none");
  assert.equal(task.reviewer_session_id, null);
  assert.deepEqual(task.reviewer_session_ids, []);
  assert.equal(task.review_requested_at, null);
  assert.equal(task.review_started_at, null);
  assert.equal(task.review_round, 0);
  assert.equal(task.review_deadline_at, null);
  assert.equal(task.review_mode, "none");
});

test("create ignores legacy kind/review_of and never refuses depth", async (t) => {
  const { tasks } = fixture(t);
  const work = await tasks.create(ROOT, { title: "work" });
  const review = await tasks.create(ROOT, {
    title: "review",
    parent_task_id: work.id,
    kind: "review",
    review_of: work.id,
  });

  assert.equal(review.parent_task_id, work.id);
  assert.equal("kind" in review, false);
  assert.equal("review_of" in review, false);

  // No REVIEW DEPTH refusal: a child of a legacy kind=review task is allowed.
  const nested = await tasks.create(ROOT, { title: "nested", parent_task_id: review.id, kind: "review" });
  assert.ok(nested.id);
});

test("review model fields persist and come back from list/get", async (t) => {
  const { store, tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "persist", review_mode: "self" });

  const row = store.readTasks(ROOT).tasks[task.id];
  assert.equal(row.review_state, "none");
  assert.equal(row.review_mode, "self");
  for (const key of REVIEW_FIELDS) assert.deepEqual(row[key], task[key], key);

  const fetched = tasks.get(ROOT, task.id);
  const listed = tasks.list(ROOT).find((item) => item.id === task.id);
  for (const key of REVIEW_FIELDS) {
    assert.deepEqual(fetched[key], task[key], `get ${key}`);
    assert.deepEqual(listed[key], task[key], `list ${key}`);
  }
});



// --- board_verdict authorization -------------------------------------------

async function reviewRow(tasks, over = {}) {
  return reviewRowAt(tasks, ROOT, over);
}

async function reviewRowAt(tasks, root, over = {}) {
  const task = await tasks.create(root, { title: "verdict" });
  return tasks.transition(root, task.id, "review", {
    review_state: "active",
    review_mode: "subagent",
    reviewer_session_id: null,
    reviewer_session_ids: [],
    ...over,
  });
}

function verdictTool(store, tasks) {
  return taskVerdictTool({ ctx: { session: { get: async () => null } }, store, tasks });
}

function verdictToolWithSessions(store, tasks, sessions) {
  return taskVerdictTool({
    ctx: { session: { get: async ({ sessionID }) => (sessions && sessions[sessionID]) || null } },
    store,
    tasks,
  });
}

test("board_verdict: the root (main) session may verdict even with a reviewer seated", async (t) => {
  const { store, tasks } = fixture(t);
  const row = await reviewRow(tasks, { reviewer_session_id: "ses-rev", reviewer_session_ids: ["ses-rev"] });
  const out = await verdictTool(store, tasks).execute(
    { task_id: row.id, verdict: "done", evidence: "main checked" },
    { sessionID: ROOT },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  assert.equal(tasks.get(ROOT, row.id).status, "done");
});

test("board_verdict: a seated reviewer may verdict", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-rev")]: ROOT });
  const row = await reviewRow(tasks, { reviewer_session_id: "ses-rev", reviewer_session_ids: ["ses-rev"] });
  const out = await verdictTool(store, tasks).execute(
    { task_id: row.id, verdict: "done", evidence: "reviewed" },
    { sessionID: "ses-rev" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  assert.equal(tasks.get(ROOT, row.id).status, "done");
});

test("board_verdict: the task's own worker is refused", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-w")]: ROOT });
  const row = await reviewRow(tasks, { session_id: "ses-w" });
  const out = await verdictTool(store, tasks).execute(
    { task_id: row.id, verdict: "done", evidence: "trust me" },
    { sessionID: "ses-w" },
  );
  assert.equal(out.isError, true);
  assert.match(JSON.parse(out.content).message, /worker cannot verdict itself/);
  assert.equal(tasks.get(ROOT, row.id).status, "review");
});

test("board_verdict: an unrelated bound session is refused", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-x")]: ROOT });
  const row = await reviewRow(tasks, { reviewer_session_id: "ses-rev", reviewer_session_ids: ["ses-rev"] });
  const out = await verdictTool(store, tasks).execute(
    { task_id: row.id, verdict: "done", evidence: "not mine" },
    { sessionID: "ses-x" },
  );
  assert.equal(out.isError, true);
  assert.equal(tasks.get(ROOT, row.id).status, "review");
});

// --- board_verdict with a board-name root -----------------------------------

const NAME_ROOT = "swarm-build";

test("board_verdict: a top-level bound session is main when the root is a name", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-name-main")]: NAME_ROOT });
  const row = await reviewRowAt(tasks, NAME_ROOT, {
    reviewer_session_id: "ses-rev",
    reviewer_session_ids: ["ses-rev"],
  });
  const out = await verdictToolWithSessions(store, tasks, { "ses-name-main": {} }).execute(
    { task_id: row.id, verdict: "done", evidence: "main checked" },
    { sessionID: "ses-name-main" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  assert.equal(tasks.get(NAME_ROOT, row.id).status, "done");
});

test("board_verdict: a child session cannot pass as main by holding the root bind", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-name-child")]: NAME_ROOT });
  const row = await reviewRowAt(tasks, NAME_ROOT, {
    reviewer_session_id: "ses-rev",
    reviewer_session_ids: ["ses-rev"],
  });
  const out = await verdictToolWithSessions(store, tasks, {
    "ses-name-child": { parentID: "ses-name-main" },
  }).execute({ task_id: row.id, verdict: "done", evidence: "child" }, { sessionID: "ses-name-child" });
  assert.equal(out.isError, true);
  assert.match(JSON.parse(out.content).message, /Only the assigned reviewer/);
  assert.equal(tasks.get(NAME_ROOT, row.id).status, "review");
});

test("board_verdict: the task's own worker is refused even when top-level", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-name-w")]: NAME_ROOT });
  const row = await reviewRowAt(tasks, NAME_ROOT, { session_id: "ses-name-w" });
  const out = await verdictToolWithSessions(store, tasks, { "ses-name-w": {} }).execute(
    { task_id: row.id, verdict: "done", evidence: "trust me" },
    { sessionID: "ses-name-w" },
  );
  assert.equal(out.isError, true);
  assert.match(JSON.parse(out.content).message, /worker cannot verdict itself/);
  assert.equal(tasks.get(NAME_ROOT, row.id).status, "review");
});

test("board_verdict: a seated reviewer is allowed when the root is a name", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-name-rev")]: NAME_ROOT });
  const row = await reviewRowAt(tasks, NAME_ROOT, {
    reviewer_session_id: "ses-name-rev",
    reviewer_session_ids: ["ses-name-rev"],
  });
  const out = await verdictToolWithSessions(store, tasks, {
    "ses-name-rev": { parentID: "ses-name-main" },
  }).execute({ task_id: row.id, verdict: "done", evidence: "reviewed" }, { sessionID: "ses-name-rev" });
  assert.ok(!JSON.parse(out.content).error, out.content);
  assert.equal(tasks.get(NAME_ROOT, row.id).status, "done");
});

test("board_verdict: the root's recorded owner is main", async (t) => {
  const { store } = fixture(t);
  store.writeBoard(NAME_ROOT, {
    root: NAME_ROOT,
    next_seq: 1,
    messages: [],
    participants: [],
    dedupe: {},
    read_cursors: {},
    owner: "ses-name-owner",
  });
  const topLevel = async () => ({});
  assert.equal(await store.isCallerMain(NAME_ROOT, "ses-name-owner", topLevel), true);
  assert.equal(await store.isCallerMain(NAME_ROOT, "ses-name-other", topLevel), false);
  // A child never passes, owner or not.
  assert.equal(
    await store.isCallerMain(NAME_ROOT, "ses-name-owner", async () => ({ parentID: "ses-name-main" })),
    false,
  );
});

test("board_verdict: unavailable session lookup falls back to refusing", async (t) => {
  const { store, tasks } = fixture(t);
  store.writeBind({ [sanitize("ses-name-nolookup")]: NAME_ROOT });
  const row = await reviewRowAt(tasks, NAME_ROOT, {
    reviewer_session_id: "ses-rev",
    reviewer_session_ids: ["ses-rev"],
  });
  const out = await verdictTool(store, tasks).execute(
    { task_id: row.id, verdict: "done", evidence: "no lookup" },
    { sessionID: "ses-name-nolookup" },
  );
  assert.equal(out.isError, true);
  assert.equal(tasks.get(NAME_ROOT, row.id).status, "review");
});
