// B1-B4: per-caller worker budgets and dispatch identity.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { TaskService } from "../src/tasks/index.js";
import { BoardStore } from "../src/store.js";
import { registerTools } from "../src/tools.js";
import { createAdmission } from "../src/admission/index.js";

function setup(config) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-nest-"));
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: config || {} });
  return { dir, store, tasks, root: "root1" };
}

async function makeTasks(tasks, root, n) {
  const out = [];
  for (let i = 0; i < n; i += 1) {
    out.push(await tasks.create(root, { title: `t${i}`, agent: "worker" }));
  }
  return out;
}

test("B1: two callers each run 5; the 6th for one is refused per-caller", async () => {
  const { store, tasks, root } = setup();
  store.writeBind({ ses_a: root, ses_b: root });
  const list = await makeTasks(tasks, root, 11);

  for (let i = 0; i < 5; i += 1) {
    const r = await tasks.admit(root, list[i].header, "ses_a");
    assert.equal(r.ok, true, `a task ${i} should admit`);
  }
  const sixth = await tasks.admit(root, list[5].header, "ses_a");
  assert.equal(sixth.ok, false);
  assert.match(sixth.reason, /your 5 worker slots are full, wait for a RESULT/);

  const other = await tasks.admit(root, list[10].header, "ses_b");
  assert.equal(other.ok, true, "the other caller still dispatches");
});

test("B2: no global cap; more than 15 total admits across distinct callers", async () => {
  const { store, tasks, root } = setup();
  const callers = ["ses_1", "ses_2", "ses_3", "ses_4"];
  store.writeBind(Object.fromEntries(callers.map((c) => [c, root])));
  const list = await makeTasks(tasks, root, 20);

  let idx = 0;
  for (const caller of callers) {
    for (let i = 0; i < 5; i += 1) {
      const r = await tasks.admit(root, list[idx].header, caller);
      assert.equal(r.ok, true, `${caller} task ${i} should admit`);
      idx += 1;
    }
  }
  assert.equal(tasks.runningCountIn(store.readTasks(root)), 20);
});

test("B3: admit stamps dispatched_by and board_digest shows mine/total", async () => {
  const { store, tasks, root } = setup();
  store.writeBind({ ses_a: root });
  const task = await tasks.create(root, { title: "one" });
  const admitted = await tasks.admit(root, task.header, "ses_a");
  assert.equal(admitted.ok, true);
  assert.equal(tasks.get(root, task.id).dispatched_by, "ses_a");

  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    {
      ctx: { session: { get: async () => ({}) } },
      store,
      tasks,
      config: { max_workers: 5 },
    },
  );
  const digest = await tools.get("board_digest").execute({}, { sessionID: "ses_a" });
  assert.match(digest.content, /mine: 1\/5 \(caller ses_a\)/);
  assert.match(digest.content, /total: 1 running/);
  assert.doesNotMatch(digest.content, /\/15/);
});

test("B4: an unbound caller is refused; after board_attach the dispatch is admitted", async () => {
  const { store, tasks, root } = setup();
  const task = await tasks.create(root, { title: "x" });

  const admission = createAdmission({
    ctx: { session: { get: async () => ({}) } },
    store,
    tasks,
    config: { root },
  });
  const verdict = await admission.beforeTool({
    tool: "subagent",
    sessionID: "ses_child",
    root,
    input: { prompt: `${task.header}\nhello` },
  });
  assert.ok(verdict && verdict.block);
  assert.match(verdict.content, /caller not allowed/);
  assert.match(verdict.content, /board_attach\(root="root1"\)/);

  const denied = await tasks.admit(root, task.header, "ses_child");
  assert.equal(denied.ok, false);
  assert.equal(denied.reason, "caller not allowed");

  // board_attach(root) writes the bind for this session.
  store.writeBind({ ses_child: root });
  const admitted = await tasks.admit(root, task.header, "ses_child");
  assert.equal(admitted.ok, true);
  assert.equal(tasks.get(root, task.id).dispatched_by, "ses_child");
});

test("B5: a task-session caller with no bind is authorized; unknown session is not", async () => {
  const { store, tasks, root } = setup();
  const own = await tasks.create(root, { title: "own" });
  await tasks.admit(root, own.header, root);
  await tasks.bindSession(root, own.id, "ses_child");
  assert.equal(tasks.get(root, own.id).session_id, "ses_child");

  assert.equal(store.isCallerAuthorized(root, "ses_child"), true);
  assert.equal(store.isCallerAuthorized(root, "ses_unknown"), false);

  const next = await tasks.create(root, { title: "next" });
  const admitted = await tasks.admit(root, next.header, "ses_child");
  assert.equal(admitted.ok, true, "an attached child may dispatch");
});

test("B6: a nested child inherits the parent root, then admits and claims", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-nest-inherit-"));
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: {}, worktrees: {} });
  const root = "root1";
  store.writeBind({ ses_parent: root });
  const task = await tasks.create(root, { title: "nested", workspace: "direct" });

  // Before inheritance the grandchild has no bind, so its dispatch is refused.
  const denied = await tasks.admit(root, task.header, "ses_grandchild");
  assert.equal(denied.ok, false);
  assert.equal(denied.reason, "caller not allowed");

  // The hook walk writes the inherited root bind for the grandchild.
  store.writeBind({ ...store.readBind(), ses_grandchild: root });
  const admitted = await tasks.admit(root, task.header, "ses_grandchild");
  assert.equal(admitted.ok, true);
  assert.equal(tasks.get(root, task.id).status, "dispatching");

  const claimed = await tasks.claim(root, task.id, { workspace: "direct", baseDir: dir });
  assert.equal(claimed.worktree.mode, "direct");
  assert.equal(claimed.worktree.path, dir);
});
