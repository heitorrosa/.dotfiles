import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";

import { registerTools } from "../src/tools.js";

function git(cwd, args) {
  return execFileSync("git", ["-C", cwd, ...args], { encoding: "utf8" });
}

function fixture() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-merge-"));
  const repo = path.join(dir, "repo");
  fs.mkdirSync(repo);
  git(repo, ["init", "-b", "main"]);
  git(repo, ["config", "user.email", "t@t.local"]);
  git(repo, ["config", "user.name", "t"]);
  fs.writeFileSync(path.join(repo, "a.txt"), "line1\nline2\n");
  git(repo, ["add", "-A"]);
  git(repo, ["commit", "-m", "base"]);
  return { dir, repo };
}

function taskWorktree(dir, repo, { file = "b.txt", content = "task file\n" } = {}) {
  const wt = path.join(dir, "wt");
  git(repo, ["worktree", "add", "-b", "task-branch", wt]);
  fs.writeFileSync(path.join(wt, file), content);
  git(wt, ["add", "-A"]);
  git(wt, ["commit", "-m", "task change"]);
  return wt;
}

function depsFor(dir, repo, task, over = {}) {
  const store = {
    async withLock(_root, fn) {
      return fn();
    },
    readBoard: () => ({ messages: [], next_seq: 1, participants: [], dedupe: {} }),
    writeBoard() {},
    boardPath: (name) => path.join(dir, "board", `${name}.json`),
    readJson: () => ({}),
    writeJsonAtomic() {},
    isCallerAuthorized: () => true,
    ...over.store,
  };
  return {
    ctx: { session: { get: async () => ({}) } },
    store,
    tasks: { get: () => task, list: () => [task], transition: async () => task, ...over.tasks },
    config: { canonical_dir: repo, rate_limit_per_min: 0 },
  };
}

function mergeTool(deps) {
  const tools = new Map();
  registerTools({ add: (def) => tools.set(def.name, def) }, deps);
  return tools.get("board_merge");
}

function doneTask(wt) {
  return {
    id: "t1",
    header: "[t1;wt-t1]",
    status: "done",
    worktree: { id: "wt-t1", path: wt, branch: "task-branch", base: "HEAD", mode: "git", owned: true, removed: false },
  };
}

test("board_merge merges a done task's committed worktree change into the target", async () => {
  const { dir, repo } = fixture();
  const wt = taskWorktree(dir, repo);
  const before = git(repo, ["rev-parse", "HEAD"]).trim();
  const res = await mergeTool(depsFor(dir, repo, doneTask(wt))).execute({ task_id: "t1" }, { sessionID: "root" });
  const parsed = JSON.parse(res.content);
  assert.equal(parsed.error, undefined, res.content);
  assert.equal(fs.readFileSync(path.join(repo, "b.txt"), "utf8").replace(/\r\n/g, "\n"), "task file\n");
  assert.notEqual(parsed.head, before);
  assert.equal(parsed.head, git(repo, ["rev-parse", "HEAD"]).trim());
});

test("board_merge on conflict aborts and leaves the target byte-identical", async () => {
  const { dir, repo } = fixture();
  const wt = taskWorktree(dir, repo, { file: "a.txt", content: "task line\nline2\n" });
  fs.writeFileSync(path.join(repo, "a.txt"), "target line\nline2\n");
  git(repo, ["commit", "-am", "target change"]);
  const head = git(repo, ["rev-parse", "HEAD"]).trim();
  const bytes = fs.readFileSync(path.join(repo, "a.txt"), "utf8").replace(/\r\n/g, "\n");

  const res = await mergeTool(depsFor(dir, repo, doneTask(wt))).execute({ task_id: "t1" }, { sessionID: "root" });
  const parsed = JSON.parse(res.content);
  assert.equal(parsed.error, "Conflict");
  assert.match(parsed.message, /a\.txt/);
  assert.equal(git(repo, ["rev-parse", "HEAD"]).trim(), head);
  assert.equal(fs.readFileSync(path.join(repo, "a.txt"), "utf8").replace(/\r\n/g, "\n"), bytes);
  assert.equal(git(repo, ["status", "--porcelain"]).trim(), "");
});

test("board_merge refuses a target with uncommitted changes", async () => {
  const { dir, repo } = fixture();
  const wt = taskWorktree(dir, repo);
  fs.writeFileSync(path.join(repo, "dirty.txt"), "dirty\n");
  const res = await mergeTool(depsFor(dir, repo, doneTask(wt))).execute({ task_id: "t1" }, { sessionID: "root" });
  const parsed = JSON.parse(res.content);
  assert.equal(parsed.error, "Conflict");
  assert.match(parsed.message, /uncommitted changes/);
});

test("board_merge refuses a task that is not done", async () => {
  const { dir, repo } = fixture();
  const wt = taskWorktree(dir, repo);
  const task = { ...doneTask(wt), status: "running" };
  const res = await mergeTool(depsFor(dir, repo, task)).execute({ task_id: "t1" }, { sessionID: "root" });
  assert.match(JSON.parse(res.content).message, /merge only applies to done/);
});

test("board_merge is main/root only", async () => {
  const { dir, repo } = fixture();
  const wt = taskWorktree(dir, repo);
  const deps = depsFor(dir, repo, doneTask(wt), { store: { isCallerAuthorized: () => false } });
  const res = await mergeTool(deps).execute({ task_id: "t1" }, { sessionID: "worker" });
  assert.match(JSON.parse(res.content).message, /Only the root/);
});
