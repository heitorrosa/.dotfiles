import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks.js";
import { parseHeader } from "../src/ids.js";

const ROOT = "swarm-test";

function fixture(t, config = { max_workers: 3, worktree_base: "HEAD" }) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "swarm-tasks-"));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const store = new BoardStore({ dir });
  const calls = { create: [], remove: [], list: 0 };
  const worktrees = {
    calls,
    async create(name, from) {
      calls.create.push({ name, from });
      return {
        directory: path.join(dir, "wt", name),
        branch: `swarm/${name}`,
        base: from || "HEAD",
      };
    },
    async remove(directory, force) {
      calls.remove.push({ directory, force });
      return { removed: true };
    },
    async list() {
      calls.list += 1;
      return [];
    },
  };
  const tasks = new TaskService({ store, config, worktrees });
  return { dir, store, tasks, calls, worktrees };
}

test("create writes the full task record", async (t) => {
  const { tasks } = fixture(t);

  const task = await tasks.create(ROOT, {
    title: "build the thing",
    files_touched: ["src/**"],
    brief: "briefs/one.md",
    agent: "worker",
    max_attempts: 3,
  });

  assert.match(task.id, /^t-/);
  assert.equal(task.root, ROOT);
  assert.equal(task.goal_id, null);
  assert.equal(task.title, "build the thing");
  assert.equal(task.status, "ready");
  assert.deepEqual(task.deps, []);
  assert.equal(task.agent, "worker");
  assert.deepEqual(task.files_touched, ["src/**"]);
  assert.equal(task.worktree, null);
  assert.equal(task.header, `[${task.id};wt-${task.id}]`);
  assert.equal(task.brief, "briefs/one.md");
  assert.equal(task.session_id, null);
  assert.equal(task.attempts, 0);
  assert.equal(task.max_attempts, 3);
  assert.equal(task.deadline_at, null);
  assert.equal(task.rounds, 0);
  assert.equal(task.last_post_seq, 0);
  assert.equal(task.last_read_seq, 0);
  assert.deepEqual(task.metrics.msgs, {
    INFO: 0,
    ASK: 0,
    RESULT: 0,
    HOLD: 0,
    VETO: 0,
  });
  assert.deepEqual(task.metrics.tokens, {
    input: 0,
    output: 0,
    cache_read: 0,
    cache_write: 0,
  });
  assert.equal(task.metrics.stalls, 0);
  assert.equal(task.metrics.last_event_at, task.created_at);

  const parsed = parseHeader(task.header);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.taskId, task.id);

  const defaultBrief = await tasks.create(ROOT, { title: "no brief" });
  assert.equal(
    defaultBrief.brief,
    `.opencode/swarm/briefs/${ROOT}/${defaultBrief.id}.md`,
  );

  assert.equal(tasks.get(ROOT, task.id).id, task.id);
  assert.equal(tasks.get(ROOT, "t-missing"), null);
});

test("deps gate queued, promotion and admission reason", async (t) => {
  const { tasks } = fixture(t);

  const dep = await tasks.create(ROOT, { title: "dep" });
  const child = await tasks.create(ROOT, { title: "child", deps: [dep.id] });
  assert.equal(child.status, "queued");
  assert.deepEqual(tasks.list(ROOT, { status: "queued" }).map((x) => x.id), [
    child.id,
  ]);
  assert.deepEqual(tasks.list(ROOT).map((x) => x.id), [dep.id, child.id]);

  const blocked = await tasks.admit(ROOT, child.header, ROOT);
  assert.equal(blocked.ok, false);
  assert.match(blocked.reason, /not ready/);

  const forced = await tasks.transition(ROOT, child.id, "ready");
  assert.equal(forced.status, "ready");
  const noDeps = await tasks.admit(ROOT, child.header, ROOT);
  assert.equal(noDeps.ok, false);
  assert.match(noDeps.reason, /deps not done/);

  await tasks.transition(ROOT, dep.id, "done");
  await tasks.transition(ROOT, child.id, "queued");
  const promoted = await tasks.promoteReady(ROOT);
  assert.deepEqual(promoted, [child.id]);
  assert.equal(tasks.get(ROOT, child.id).status, "ready");
});

test("admit enforces header, caller and the worker slot cap", async (t) => {
  const { tasks, calls } = fixture(t, { max_workers: 1 });
  const a = await tasks.create(ROOT, { title: "a" });
  const b = await tasks.create(ROOT, { title: "b" });

  const badHeader = await tasks.admit(ROOT, "[t-nope;wt-t-nope]", ROOT);
  assert.equal(badHeader.ok, false);
  assert.match(badHeader.reason, /unknown task/);

  const wrongWorktree = await tasks.admit(
    ROOT,
    `[${a.id};wt-other]`,
    ROOT,
  );
  assert.equal(wrongWorktree.ok, false);
  assert.match(wrongWorktree.reason, /does not match/);

  const badCaller = await tasks.admit(ROOT, a.header, "ses-other");
  assert.equal(badCaller.ok, false);
  assert.match(badCaller.reason, /caller/);

  const first = await tasks.admit(ROOT, a.header, ROOT);
  assert.equal(first.ok, true);
  assert.equal(first.task.status, "dispatching");
  assert.equal(tasks.runningCount(ROOT), 1);
  assert.equal(calls.create.length, 0);

  const full = await tasks.admit(ROOT, b.header, ROOT);
  assert.equal(full.ok, false);
  assert.match(full.reason, /queue full/);
  assert.equal(tasks.get(ROOT, b.id).status, "ready");

  const again = await tasks.admit(ROOT, a.header, ROOT);
  assert.equal(again.ok, false);
  assert.match(again.reason, /not ready/);

  const bound = await tasks.bindSession(ROOT, a.id, "ses-a");
  assert.equal(bound.status, "running");
  assert.equal(bound.session_id, "ses-a");
  assert.equal(tasks.runningCount(ROOT), 1);

  const done = await tasks.transition(ROOT, a.id, "done");
  assert.equal(done.status, "done");
  assert.ok(done.ended_at);
  assert.equal(tasks.runningCount(ROOT), 0);

  const next = await tasks.admit(ROOT, b.header, ROOT);
  assert.equal(next.ok, true);
});

test("claim is idempotent and records the real directory", async (t) => {
  const { tasks, calls } = fixture(t);
  const task = await tasks.create(ROOT, { title: "claim me" });

  const first = await tasks.claim(ROOT, task.id);
  const second = await tasks.claim(ROOT, task.id);

  assert.equal(calls.create.length, 1);
  assert.equal(first.worktree.path, second.worktree.path);
  assert.equal(first.worktree.id, `wt-${task.id}`);
  assert.equal(first.worktree.branch, `swarm/wt-${task.id}`);
  assert.equal(first.worktree.base, "HEAD");
  assert.equal(first.worktree.owned, true);
  assert.equal(first.worktree.removed, false);
  assert.equal(first.header, second.header);
  assert.deepEqual(calls.create[0], { name: `wt-${task.id}`, from: "HEAD" });

  assert.equal(await tasks.claim(ROOT, "t-missing"), null);
});

test("attach and bindSession are idempotent per session", async (t) => {
  const { tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "attach me" });
  await tasks.claim(ROOT, task.id);
  const admitted = await tasks.admit(ROOT, task.header, ROOT);
  assert.equal(admitted.ok, true);

  const once = await tasks.attach(ROOT, task.id, "ses-1");
  assert.equal(once.status, "running");
  assert.equal(once.session_id, "ses-1");
  assert.equal(once.attached, true);
  assert.ok(once.started_at);
  const postCount = once.metrics.msgs.INFO;

  const twice = await tasks.attach(ROOT, task.id, "ses-1");
  assert.equal(twice.session_id, "ses-1");
  assert.equal(twice.started_at, once.started_at);
  assert.equal(twice.metrics.msgs.INFO, postCount);

  const thief = await tasks.attach(ROOT, task.id, "ses-2");
  assert.equal(thief.session_id, "ses-1");
  assert.equal(thief.status, "running");

  assert.equal(await tasks.attach(ROOT, "t-missing", "ses-1"), null);
});

test("transition validates status and frees slots", async (t) => {
  const { tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "move" });
  await tasks.admit(ROOT, task.header, ROOT);
  assert.equal(tasks.runningCount(ROOT), 1);

  const review = await tasks.transition(ROOT, task.id, "review");
  assert.equal(review.status, "review");
  assert.equal(tasks.runningCount(ROOT), 0);

  await assert.rejects(
    () => tasks.transition(ROOT, task.id, "bogus"),
    /invalid task status/,
  );
  assert.equal(await tasks.transition(ROOT, "t-missing", "done"), null);
});

test("release increments attempts, requeues then fails", async (t) => {
  const { tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "retry", max_attempts: 2 });

  await tasks.admit(ROOT, task.header, ROOT);
  const first = await tasks.release(ROOT, task.id);
  assert.equal(first.status, "ready");
  assert.equal(first.attempts, 1);
  assert.equal(first.session_id, null);
  assert.equal(tasks.runningCount(ROOT), 0);

  await tasks.admit(ROOT, task.header, ROOT);
  const second = await tasks.release(ROOT, task.id);
  assert.equal(second.status, "failed");
  assert.equal(second.attempts, 2);
  assert.ok(second.ended_at);

  const idle = await tasks.release(ROOT, task.id);
  assert.equal(idle.status, "failed");
  assert.equal(idle.attempts, 2);
});

test("metrics counters track posts, rounds and seq", async (t) => {
  const { tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "count me" });

  await tasks.addPost(ROOT, task.id, { type: "INFO", seq: 4, at: 1000 });
  await tasks.addPost(ROOT, task.id, { type: "INFO", seq: 9, at: 2000 });
  await tasks.addPost(ROOT, task.id, { type: "RESULT", seq: 12, at: 3000 });
  await tasks.addPost(ROOT, task.id, { type: "ASK", seq: 13, at: 3001 });
  await tasks.addPost(ROOT, task.id, { type: "BOGUS", seq: 14, at: 3002 });
  await tasks.addRound(ROOT, task.id);
  await tasks.addRound(ROOT, task.id);

  const live = tasks.get(ROOT, task.id);
  assert.equal(live.last_post_seq, 14);
  assert.equal(live.last_post_at, 3002);
  assert.equal(live.rounds, 2);
  assert.equal(live.metrics.rounds, 2);
  assert.equal(live.metrics.msgs.INFO, 3);
  assert.equal(live.metrics.msgs.RESULT, 1);
  assert.equal(live.metrics.msgs.ASK, 1);
  assert.equal(live.metrics.msgs.HOLD, 0);
  assert.ok(live.metrics.last_event_at >= 3002);

  const metrics = tasks.metrics(ROOT, task.id);
  assert.equal(metrics.task_id, task.id);
  assert.equal(metrics.status, "ready");
  assert.equal(metrics.msgs.INFO, 3);
  assert.equal(metrics.msgs.RESULT, 1);
  assert.equal(metrics.rounds, 2);

  assert.equal(tasks.metrics(ROOT, "t-missing"), null);
  assert.equal(await tasks.addPost(ROOT, "t-missing", { type: "INFO" }), null);
  assert.equal(await tasks.addRound(ROOT, "t-missing"), null);
});
