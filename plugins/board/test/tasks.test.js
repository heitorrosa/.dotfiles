import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";
import { taskCreateTool, hooksStale, HOOKS_STALE_WARNING } from "../src/tools/tasks.js";
import { markLoaded } from "../src/load-state.js";

const ROOT = "swarm-tasks-attach";

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-tasks-attach-"));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: { max_workers: 3 } });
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

test("create persists parent_task_id for any task", async (t) => {
  const { store, tasks } = fixture(t);
  const rootTask = await tasks.create(ROOT, { title: "root" });

  const child = await tasks.create(ROOT, { title: "child", parent_task_id: rootTask.id });
  assert.equal(child.parent_task_id, rootTask.id);

  const state = store.readTasks(ROOT);
  assert.equal(state.tasks[child.id].parent_task_id, rootTask.id);
});
