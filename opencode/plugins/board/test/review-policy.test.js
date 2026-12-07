import test from "node:test";
import assert from "node:assert/strict";

import { normalizeReview, pendingReviewsFor, reviewWakeText } from "../src/gates/review-policy.js";
import { wakeReview } from "../src/liveness/escalation.js";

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

test("pendingReviewsFor derives own debt from task state", () => {
  const tasks = [
    { id: "t-own", status: "review", review_state: "requested", session_id: "ses_me" },
    { id: "t-other", status: "review", review_state: "active", session_id: "ses_other" },
    { id: "t-done", status: "done", review_state: "verdict_sent", session_id: "ses_me" },
  ];
  const { own, total } = pendingReviewsFor(tasks, "ses_me");
  assert.deepEqual(own, ["t-own"]);
  assert.equal(total, 2);
});

test("pendingReviewsFor ignores review rows that are not requested or active", () => {
  const tasks = [
    { id: "t-sent", status: "review", review_state: "verdict_sent", session_id: "ses_me" },
    { id: "t-rework", status: "review", review_state: "rework", session_id: "ses_me" },
    { id: "t-none", status: "review", review_state: "none", session_id: "ses_me" },
    { id: "t-ready", status: "ready", review_state: "requested", session_id: "ses_me" },
  ];
  const { own, total } = pendingReviewsFor(tasks, "ses_me");
  assert.deepEqual(own, []);
  assert.equal(total, 0);
});

test("pendingReviewsFor accepts a Map and has no own debt for a null session", () => {
  const tasks = new Map([
    ["t-a", { id: "t-a", status: "review", review_state: "active", session_id: "ses_a" }],
    ["t-b", { id: "t-b", status: "review", review_state: "requested", session_id: "ses_b" }],
  ]);
  const { own, total } = pendingReviewsFor(tasks, null);
  assert.deepEqual(own, []);
  assert.equal(total, 2);
});

test("pendingReviewsFor returns empty for an empty board", () => {
  assert.deepEqual(pendingReviewsFor(undefined, "ses_me"), { own: [], total: 0 });
  assert.deepEqual(pendingReviewsFor([], "ses_me"), { own: [], total: 0 });
});

function wakeHarness(task, reviewTasks = [], cfg = { review_wake: true }) {
  const calls = [];
  const ctx = {
    cfg,
    wake: async (target, text) => {
      calls.push({ target, text });
    },
    now: () => 1_000_000,
    store: { readBind: () => ({ "ses_root": "root-1" }) },
    tasks: {
      get: async () => task,
      list: () => reviewTasks,
    },
  };
  return { ctx, calls };
}

test("wakeReview wakes the finished child and the root with review-debt text", async () => {
  const task = {
    id: "t-child",
    status: "review",
    session_id: "ses_child",
    created_by: "ses_child",
  };
  const reviewTasks = [
    { id: "t-child", status: "review", created_at: 1_000_000 - 4 * 60000 },
    { id: "t-old", status: "review", created_at: 1_000_000 - 11 * 60000 },
    { id: "t-done", status: "done", created_at: 0 },
  ];
  const { ctx, calls } = wakeHarness(task, reviewTasks);

  await wakeReview(ctx, "root-1", "t-child");

  assert.equal(calls.length, 2);
  assert.equal(calls[0].target, "ses_child");
  assert.match(calls[0].text, /REVIEW READY t-child|REVIEWER DONE t-child/);
  assert.equal(calls[1].target, "ses_root");
  assert.equal(
    calls[1].text,
    "[board] REVIEW DEBT: 2 task(s) awaiting verdict or reviewer, oldest t-old (11 min). Post board_verdict or dispatch the reviewer.",
  );
});

test("wakeReview does not wake when review_wake is not enabled", async () => {
  const task = { id: "t-child", status: "review", session_id: "ses_child", created_by: "ses_child" };
  const reviewTasks = [{ id: "t-child", status: "review", created_at: 1_000_000 }];
  const { ctx, calls } = wakeHarness(task, reviewTasks, { review_wake: false });

  await wakeReview(ctx, "root-1", "t-child");

  assert.deepEqual(calls, []);
});

test("wakeReview does not add a root wake when the task session is the root session", async () => {
  const task = { id: "t-own", status: "review", session_id: "ses_root", created_by: "ses_root" };
  const { ctx, calls } = wakeHarness(task, [{ id: "t-own", status: "review", created_at: 1_000_000 }]);

  await wakeReview(ctx, "root-1", "t-own");

  assert.equal(calls.length, 1);
  assert.equal(calls[0].target, "ses_root");
});

test("wakeReview does not add a root wake for a task with no bound session", async () => {
  const task = { id: "t-x", status: "review", created_by: "root-1" };
  const { ctx, calls } = wakeHarness(task, [{ id: "t-x", status: "review", created_at: 1_000_000 }]);

  await wakeReview(ctx, "root-1", "t-x");

  assert.equal(calls.length, 1);
  assert.equal(calls[0].target, "root-1");
});
