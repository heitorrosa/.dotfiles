import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";
import { headerOk } from "../src/tools/context.js";
import { worktreeRemoveTool } from "../src/tools/worktrees.js";
import { worktreeIdFor } from "../src/ids.js";

const ROOT = "swarm-worktree-key";

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-worktree-key-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const store = new BoardStore({ dir });
  const created = [];
  const removed = [];
  const worktrees = {
    async create(name) {
      const entry = String(name);
      created.push(entry);
      const directory = path.join(dir, "trees", entry);
      fs.mkdirSync(directory, { recursive: true });
      return { directory };
    },
    async remove(directory, force) {
      removed.push({ directory, force });
    },
  };
  const tasks = new TaskService({ store, worktrees, config: { max_workers: 5 } });
  return { store, tasks, created, removed };
}

test("two tasks with one worktree_key share one worktree path and branch", async (t) => {
  const { tasks, created } = fixture(t);
  const a = await tasks.create(ROOT, { title: "a", worktree_key: "problem-1" });
  const b = await tasks.create(ROOT, { title: "b", worktree_key: "problem-1" });
  assert.equal(a.worktree_key, "problem-1");
  assert.equal(a.header, `[${a.id};wt-problem-1]`, "header is derived from the key");

  const ca = await tasks.claim(ROOT, a.id, { baseDir: ROOT });
  const cb = await tasks.claim(ROOT, b.id, { baseDir: ROOT });
  assert.equal(ca.worktree.id, "wt-problem-1");
  assert.equal(cb.worktree.id, "wt-problem-1");
  assert.equal(ca.worktree.path, cb.worktree.path, "same path");
  assert.equal(ca.worktree.branch, cb.worktree.branch, "same branch");
  assert.equal(created.length, 1, "one host worktree for one key");
});

test("a second worktree_key gets its own worktree", async (t) => {
  const { tasks, created } = fixture(t);
  const a = await tasks.create(ROOT, { title: "a", worktree_key: "problem-1" });
  const c = await tasks.create(ROOT, { title: "c", worktree_key: "problem-2" });
  const ca = await tasks.claim(ROOT, a.id, { baseDir: ROOT });
  const cc = await tasks.claim(ROOT, c.id, { baseDir: ROOT });
  assert.equal(created.length, 2);
  assert.notEqual(ca.worktree.path, cc.worktree.path);
  assert.equal(ca.worktree.id, "wt-problem-1");
  assert.equal(cc.worktree.id, "wt-problem-2");
});

test("removal is refused while a sibling sharing the worktree is live", async (t) => {
  const { store, tasks, removed } = fixture(t);
  const a = await tasks.create(ROOT, { title: "a", worktree_key: "problem-1" });
  const b = await tasks.create(ROOT, { title: "b", worktree_key: "problem-1" });
  const ca = await tasks.claim(ROOT, a.id, { baseDir: ROOT });
  await tasks.claim(ROOT, b.id, { baseDir: ROOT });

  const tool = worktreeRemoveTool({ ctx: { config: {}, session: { get: async () => null } }, store, tasks });
  const refused = JSON.parse((await tool.execute({ task_id: a.id, force: true }, { sessionID: ROOT })).content);
  assert.match(refused.message, /shared with live sibling/);
  assert.equal(removed.length, 0, "nothing removed while the sibling is live");

  await tasks.transition(ROOT, b.id, "done");
  const ok = JSON.parse((await tool.execute({ task_id: a.id, force: true }, { sessionID: ROOT })).content);
  assert.equal(ok.ok, true);
  assert.equal(ok.removed, ca.worktree.path);
  assert.equal(removed.length, 1);
  assert.deepEqual(removed[0], { directory: ca.worktree.path, force: true });
  assert.equal(tasks.get(ROOT, a.id).worktree.removed, true);
});

test("the old [task;wt-task] header still admits, and the key header admits", async (t) => {
  const { tasks } = fixture(t);
  const old = await tasks.create(ROOT, { title: "old", worktree_key: "problem-h" });
  const legacyHeader = `[${old.id};${worktreeIdFor(old.id)}]`;
  assert.equal(headerOk(old, legacyHeader).ok, true);
  assert.equal(headerOk(old, old.header).ok, true);
  assert.equal(headerOk(old, `[${old.id};wt-nope]`).ok, false);
  assert.equal((await tasks.admit(ROOT, legacyHeader, ROOT)).ok, true);

  const keyed = await tasks.create(ROOT, { title: "keyed", worktree_key: "problem-h" });
  assert.equal((await tasks.admit(ROOT, keyed.header, ROOT)).ok, true);
});

test("role is recorded as task metadata and both fields stay absent when not given", async (t) => {
  const { tasks } = fixture(t);
  const reviewer = await tasks.create(ROOT, { title: "r", role: "reviewer" });
  assert.equal(reviewer.role, "reviewer");
  assert.equal(tasks.get(ROOT, reviewer.id).role, "reviewer");

  const plain = await tasks.create(ROOT, { title: "p" });
  assert.equal("role" in plain, false);
  assert.equal("worktree_key" in plain, false);
});
