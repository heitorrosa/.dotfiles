import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { normalizeReview, pendingReviewsFor, reviewWakeText } from "../src/gates/review-policy.js";
import { TaskService } from "../src/tasks/index.js";
import { BoardStore } from "../src/store.js";

function tempService() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-review-"));
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: {}, now: Date.now });
  return { dir, store, tasks, root: "test-root" };
}

test("normalize defaults: task is subagent, review is self", () => {
  const work = normalizeReview({});
  assert.equal(work.kind, "task");
  assert.equal(work.review_mode, "subagent");
  assert.equal(work.review_of, null);
  assert.equal(work.parent_task_id, null);

  const review = normalizeReview({ kind: "review" });
  assert.equal(review.kind, "review");
  assert.equal(review.review_mode, "self");
});

test("normalize explicit modes and review_of are preserved", () => {
  const explicit = normalizeReview({ kind: "review", review_mode: "subagent" });
  assert.equal(explicit.review_mode, "subagent");
  const work = normalizeReview({ kind: "task", review_mode: "self" });
  assert.equal(work.review_mode, "self");
  const reviewOf = normalizeReview({ review_of: "t-parent" });
  assert.equal(reviewOf.kind, "review");
  assert.equal(reviewOf.review_of, "t-parent");
});

test("reviewWakeText names the mode and the review target", () => {
  const reviewer = reviewWakeText({ id: "t-r", kind: "review", review_of: "t-w" });
  assert.match(reviewer, /REVIEWER DONE t-r/);
  assert.match(reviewer, /for t-w/);

  const self = reviewWakeText({ id: "t-s", review_mode: "self" });
  assert.match(self, /REVIEW READY t-s/);
  assert.match(self, /mode=self/);

  const sub = reviewWakeText({ id: "t-x", review_mode: "subagent" });
  assert.match(sub, /mode=subagent/);
  assert.match(sub, /parent_task_id=t-x/);
});

test("pendingReviewsFor splits own and child debt by review_of/parent_task_id", () => {
  const state = new Map([
    ["t-own", { id: "t-own" }],
    ["t-child", { id: "t-child", review_of: "t-own" }],
    ["t-other", { id: "t-other", parent_task_id: "t-someone-else" }],
  ]);
  const { own, child } = pendingReviewsFor(state, ["t-own"]);
  assert.deepEqual(own, ["t-own"]);
  assert.deepEqual(child, ["t-child"]);
});

test("pendingReviewsFor ignores terminal and unrelated records", () => {
  const state = [
    { id: "t-own", status: "done" },
    { id: "t-child", review_of: "t-own", status: "review" },
    { id: "t-foreign", review_of: "t-nope" },
  ];
  const { own, child } = pendingReviewsFor(state, ["t-own"]);
  assert.deepEqual(own, []);
  assert.deepEqual(child, ["t-child"]);
});

test("create stores kind, review_of, parent_task_id and review_mode", async () => {
  const { tasks, root } = tempService();
  const work = await tasks.create(root, { title: "work" });
  assert.equal(work.kind, "task");
  assert.equal(work.review_mode, "subagent");

  const review = await tasks.create(root, {
    title: "review",
    kind: "review",
    parent_task_id: work.id,
    review_mode: "self",
  });
  assert.equal(review.kind, "review");
  assert.equal(review.parent_task_id, work.id);
  assert.equal(review.review_of, work.id);
  assert.equal(review.review_mode, "self");
});

test("depth refusal when parent_task_id is already a review task", async () => {
  const { tasks, root } = tempService();
  const work = await tasks.create(root, { title: "work" });
  const review = await tasks.create(root, { title: "review", kind: "review", parent_task_id: work.id });
  await assert.rejects(
    () => tasks.create(root, { title: "nested", kind: "review", parent_task_id: review.id }),
    /REVIEW DEPTH: .* is already a review task\./,
  );
});

test("depth refusal via review_of alone (no parent_task_id)", async () => {
  const { tasks, root } = tempService();
  const work = await tasks.create(root, { title: "work" });
  const review = await tasks.create(root, { title: "review", kind: "review", parent_task_id: work.id });
  await assert.rejects(
    () => tasks.create(root, { title: "bypass", review_of: review.id }),
    /REVIEW DEPTH: .* is already a review task\./,
  );
});
