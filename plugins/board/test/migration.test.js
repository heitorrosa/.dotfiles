import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";

const ROOT = "swarm-migration";

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-migration-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return new BoardStore({ dir });
}

function task(id, extra = {}) {
  return {
    id,
    root: ROOT,
    title: id,
    status: "ready",
    deps: [],
    session_id: null,
    session_ids: [],
    created_at: 1_000,
    ...extra,
  };
}

function writeLegacy(store, tasks) {
  const state = {
    root: ROOT,
    next_seq: 10,
    next_task: 10,
    tasks: Object.fromEntries(tasks.map((row) => [row.id, row])),
    order: tasks.map((row) => row.id),
  };
  store.writeTasks(ROOT, state);
  return state;
}

test("legacy review rows fold into the source seat and are cancelled", (t) => {
  const store = fixture(t);
  writeLegacy(store, [
    task("t-work", { status: "review", created_at: 2_000 }),
    task("t-rev", {
      title: "review: t-work",
      status: "running",
      kind: "review",
      review_of: "t-work",
      parent_task_id: "t-work",
      session_id: "ses-rev",
      session_ids: ["ses-rev"],
      started_at: 5_000,
      created_at: 4_000,
      deadline_at: 9_000,
      review_mode: "subagent",
    }),
  ]);

  const state = store.readTasks(ROOT);
  const work = state.tasks["t-work"];
  const rev = state.tasks["t-rev"];

  assert.equal(work.review_state, "active");
  assert.equal(work.reviewer_session_id, "ses-rev");
  assert.deepEqual(work.reviewer_session_ids, ["ses-rev"]);
  assert.equal(work.review_requested_at, 4_000);
  assert.equal(work.review_started_at, 5_000);
  assert.equal(work.review_deadline_at, 9_000);
  assert.equal(work.review_mode, "subagent");

  assert.equal(rev.status, "cancelled");
  assert.equal(state.order.length, 2, "no new review row is created");
  assert.deepEqual(Object.keys(state.tasks).sort(), ["t-rev", "t-work"]);
});

test("a not-yet-started legacy review maps to requested", (t) => {
  const store = fixture(t);
  writeLegacy(store, [
    task("t-work", { status: "review" }),
    task("t-rev", {
      status: "ready",
      kind: "review",
      review_of: "t-work",
      session_id: "ses-rev",
      created_at: 3_000,
    }),
  ]);

  const work = store.readTasks(ROOT).tasks["t-work"];
  assert.equal(work.review_state, "requested");
  assert.equal(work.review_started_at, null);
  assert.equal(work.review_requested_at, 3_000);
  assert.equal(work.reviewer_session_id, "ses-rev");
});

test("legacy review with no source is left cancelled", (t) => {
  const store = fixture(t);
  writeLegacy(store, [
    task("t-orphan", {
      status: "review",
      kind: "review",
      review_of: "t-missing",
      session_id: "ses-orphan",
    }),
  ]);

  const state = store.readTasks(ROOT);
  assert.equal(state.tasks["t-orphan"].status, "cancelled");
  assert.equal(state.order.length, 1);
});

test("legacy tasks get review defaults; migration is idempotent", (t) => {
  const store = fixture(t);
  writeLegacy(store, [
    task("t-plain"),
    task("t-work", { status: "review" }),
    task("t-rev", {
      status: "running",
      kind: "review",
      review_of: "t-work",
      session_id: "ses-rev",
      session_ids: ["ses-rev"],
      started_at: 5_000,
    }),
  ]);

  const plain = store.readTasks(ROOT).tasks["t-plain"];
  assert.equal(plain.review_state, "none");
  assert.equal(plain.reviewer_session_id, null);
  assert.deepEqual(plain.reviewer_session_ids, []);
  assert.equal(plain.review_round, 0);
  assert.equal(plain.review_mode, "none");

  const once = store.readTasks(ROOT);
  const twice = store.readTasks(ROOT);
  assert.deepEqual(twice.tasks["t-work"], once.tasks["t-work"]);
  assert.deepEqual(twice.tasks["t-work"].reviewer_session_ids, ["ses-rev"]);
  assert.equal(twice.tasks["t-rev"].status, "cancelled");
});
