// boardctl: the operator CLI over the board store. Each subcommand runs as a
// real child process against a temporary board directory, so the lock, the
// atomic writes and the argv surface are exercised end to end.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";

const CLI = fileURLToPath(new URL("../bin/boardctl.js", import.meta.url));
const ROOT = "root1";

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "boardctl-"));
}

function write(dir, name, content) {
  const p = path.join(dir, name);
  fs.writeFileSync(p, content, "utf8");
  return p;
}

function parse(out) {
  try {
    return JSON.parse(out);
  } catch {
    return null;
  }
}

function run(dir, args) {
  const res = spawnSync(process.execPath, [CLI, ...args, "--board-dir", dir], { encoding: "utf8" });
  return { status: res.status, stdout: res.stdout, stderr: res.stderr, json: parse(res.stdout) };
}

function runAsync(dir, args) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [CLI, ...args, "--board-dir", dir], {
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (d) => (stdout += d));
    child.stderr.on("data", (d) => (stderr += d));
    child.on("close", (status) => resolve({ status, stdout, stderr, json: parse(stdout) }));
  });
}

function createTask(dir, extra = [], root = ROOT) {
  const brief = write(dir, `brief-${Math.random().toString(36).slice(2)}.md`, "# brief\n");
  const res = run(dir, ["task-create", "--root", root, "--title", "A task", "--brief-file", brief, ...extra]);
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.equal(res.json.ok, true);
  return res.json;
}

async function reviewTask(dir, root = ROOT) {
  const created = createTask(dir, [], root);
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: {} });
  await tasks.transition(root, created.task_id, "review", {
    review_state: "active",
    reviewer_session_id: "ses_reviewer",
  });
  return created;
}

// -- task-create ------------------------------------------------------------

test("task-create writes a ready task with brief, files and agent", () => {
  const dir = tmpDir();
  const brief = write(dir, "brief.md", "# brief\n");
  const res = run(dir, [
    "task-create",
    "--root", ROOT,
    "--title", "Build the thing",
    "--brief-file", brief,
    "--files", "a.js", "b.js",
    "--agent", "worker",
  ]);
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.equal(res.json.ok, true);
  assert.match(res.json.task_id, /^t-/);
  assert.equal(res.json.worktree_id, `wt-${res.json.task_id}`);
  assert.equal(res.json.header, `[${res.json.task_id};${res.json.worktree_id}]`);
  assert.equal(res.json.status, "ready");
  assert.equal(res.json.brief, brief);

  const store = new BoardStore({ dir });
  const task = store.readTasks(ROOT).tasks[res.json.task_id];
  assert.equal(task.title, "Build the thing");
  assert.deepEqual(task.files_touched, ["a.js", "b.js"]);
  assert.equal(task.agent, "worker");
  assert.equal(task.created_by, "boardctl");
});

test("task-create with unmet deps lands queued", () => {
  const dir = tmpDir();
  const res = createTask(dir, ["--deps", "t-missing"]);
  assert.equal(res.status, "queued");
});

test("task-create rejects missing root, title and brief file", () => {
  const dir = tmpDir();
  const brief = write(dir, "brief.md", "# brief\n");
  let res = run(dir, ["task-create", "--title", "x", "--brief-file", brief]);
  assert.equal(res.status, 2);
  assert.equal(res.json.ok, false);
  res = run(dir, ["task-create", "--root", ROOT, "--brief-file", brief]);
  assert.equal(res.status, 2);
  res = run(dir, ["task-create", "--root", ROOT, "--title", "x", "--brief-file", path.join(dir, "nope.md")]);
  assert.equal(res.status, 2);
});

test("usage errors: unknown subcommand and unknown option exit 2", () => {
  const dir = tmpDir();
  let res = run(dir, ["frobnicate"]);
  assert.equal(res.status, 2);
  assert.match(res.json.error, /unknown subcommand/);
  res = run(dir, ["read", "--bogus", "x"]);
  assert.equal(res.status, 2);
  assert.match(res.json.error, /unknown option/);
});

// -- post --------------------------------------------------------------------

test("post appends a message under the board lock and counts it on the task", () => {
  const dir = tmpDir();
  const created = createTask(dir);
  const body = write(dir, "body.md", `[${created.task_id};${created.worktree_id}] RESULT: all done\n`);
  const res = run(dir, ["post", "--to", "ALL", "--type", "RESULT", "--body-file", body, "--task", created.task_id]);
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.equal(res.json.ok, true);
  assert.equal(res.json.seq, 1);
  assert.equal(res.json.from, "main");
  assert.equal(res.json.task_id, created.task_id);

  const store = new BoardStore({ dir });
  const board = store.readBoard(ROOT);
  assert.equal(board.messages.length, 1);
  assert.equal(board.messages[0].id, res.json.id);
  assert.equal(board.messages[0].type, "RESULT");
  assert.equal(board.messages[0].task_id, created.task_id);
  assert.deepEqual(board.participants, ["main"]);
  assert.equal(board.next_seq, 2);

  const task = store.readTasks(ROOT).tasks[created.task_id];
  assert.equal(task.last_post_seq, 1);
  assert.equal(task.metrics.msgs.RESULT, 1);
});

test("post rejects an unknown type, a missing body file and an empty body", () => {
  const dir = tmpDir();
  createTask(dir);
  const body = write(dir, "body.md", "hello\n");
  let res = run(dir, ["post", "--to", "ALL", "--type", "STATUS", "--body-file", body]);
  assert.equal(res.status, 2);
  assert.match(res.json.error, /--type must be one of/);
  res = run(dir, ["post", "--to", "ALL", "--type", "INFO", "--body-file", path.join(dir, "nope.md")]);
  assert.equal(res.status, 2);
  const empty = write(dir, "empty.md", "   \n");
  res = run(dir, ["post", "--to", "ALL", "--type", "INFO", "--body-file", empty]);
  assert.equal(res.status, 2);
  assert.match(res.json.error, /empty/);
});

// -- verdict -----------------------------------------------------------------

test("verdict done completes the task and promotes dependents", async () => {
  const dir = tmpDir();
  const created = await reviewTask(dir);
  const dep = createTask(dir, ["--deps", created.task_id]);
  assert.equal(dep.status, "queued");
  const evidence = write(dir, "evidence.md", "gate green; 239 tests pass\n");

  const res = run(dir, ["verdict", "--task", created.task_id, "--decision", "done", "--evidence", evidence]);
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.equal(res.json.ok, true);
  assert.equal(res.json.status, "done");
  assert.equal(res.json.last_verdict, "done");

  const store = new BoardStore({ dir });
  const task = store.readTasks(ROOT).tasks[created.task_id];
  assert.equal(task.status, "done");
  assert.equal(task.last_verdict, "done");
  assert.equal(task.evidence, "gate green; 239 tests pass");
  assert.equal(task.review_state, "none");
  assert.equal(store.readTasks(ROOT).tasks[dep.task_id].status, "ready");
});

test("verdict rework sends the task back to ready with a new review round", async () => {
  const dir = tmpDir();
  const created = await reviewTask(dir);
  const evidence = write(dir, "rework.md", "missing the lock test\n");
  const res = run(dir, ["verdict", "--task", created.task_id, "--decision", "rework", "--evidence", evidence]);
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.equal(res.json.status, "ready");
  assert.equal(res.json.last_verdict, "rework");

  const task = new BoardStore({ dir }).readTasks(ROOT).tasks[created.task_id];
  assert.equal(task.review_state, "rework");
  assert.equal(task.review_round, 1);
  assert.equal(task.session_id, null);
});

test("verdict rejects a non-review task, an unknown task and a bad decision", async () => {
  const dir = tmpDir();
  const created = createTask(dir);
  const evidence = write(dir, "evidence.md", "evidence\n");
  let res = run(dir, ["verdict", "--task", created.task_id, "--decision", "done", "--evidence", evidence]);
  assert.equal(res.status, 1);
  assert.match(res.json.error, /not review/);

  await reviewTask(dir);
  res = run(dir, ["verdict", "--task", "t-nope", "--decision", "done", "--evidence", evidence]);
  assert.equal(res.status, 1);
  assert.match(res.json.error, /unknown task/);

  const review = await reviewTask(dir);
  res = run(dir, ["verdict", "--task", review.task_id, "--decision", "maybe", "--evidence", evidence]);
  assert.equal(res.status, 2);
  assert.match(res.json.error, /--decision/);
});

// -- read --------------------------------------------------------------------

test("read returns messages after --since, with cursor and participants", () => {
  const dir = tmpDir();
  createTask(dir);
  const first = run(dir, ["post", "--to", "ALL", "--type", "INFO", "--body-file", write(dir, "b1.md", "first\n")]);
  const second = run(dir, ["post", "--to", "ALL", "--type", "RESULT", "--body-file", write(dir, "b2.md", "second\n")]);

  const res = run(dir, ["read", "--since", first.json.id, "--json"]);
  assert.equal(res.status, 0);
  assert.equal(res.json.ok, true);
  assert.equal(res.json.root, ROOT);
  assert.equal(res.json.messages.length, 1);
  assert.equal(res.json.messages[0].id, second.json.id);
  assert.equal(res.json.cursor, second.json.id);
  assert.equal(res.json.hasMore, false);
  assert.deepEqual(res.json.participants, ["main"]);

  const text = run(dir, ["read"]);
  assert.match(text.stdout, /main -> ALL \[INFO\] first/);
  assert.match(text.stdout, /main -> ALL \[RESULT\] second/);
});

test("read infers the only board root when --root is omitted", () => {
  const dir = tmpDir();
  createTask(dir);
  const res = run(dir, ["read", "--json"]);
  assert.equal(res.status, 0);
  assert.equal(res.json.root, ROOT);
});

// -- lock contention ---------------------------------------------------------

test("boardctl waits for a lock held briefly by another process", async () => {
  const dir = tmpDir();
  const store = new BoardStore({ dir });
  let release;
  const gate = new Promise((resolve) => (release = resolve));
  const holder = store.withLock(ROOT, () => gate);
  setTimeout(release, 200);
  const brief = write(dir, "brief.md", "# brief\n");
  const res = await runAsync(dir, ["task-create", "--root", ROOT, "--title", "waits", "--brief-file", brief]);
  await holder;
  assert.equal(res.status, 0, res.stdout + res.stderr);
  assert.equal(res.json.ok, true);
});

test("a live lock makes boardctl fail instead of writing outside it", () => {
  const dir = tmpDir();
  const lock = path.join(dir, `${ROOT}.lock`);
  fs.mkdirSync(lock, { recursive: true });
  fs.writeFileSync(
    path.join(lock, "lease.json"),
    JSON.stringify({ pid: process.pid, hostname: os.hostname(), acquired_at: Date.now(), heartbeat_at: Date.now() }),
  );
  const brief = write(dir, "brief.md", "# brief\n");
  const res = run(dir, ["task-create", "--root", ROOT, "--title", "blocked", "--brief-file", brief]);
  assert.equal(res.status, 1);
  assert.equal(res.json.ok, false);
  assert.match(res.json.error, /lock busy/);
  assert.equal(fs.existsSync(path.join(dir, `${ROOT}.tasks.json`)), false);
});
