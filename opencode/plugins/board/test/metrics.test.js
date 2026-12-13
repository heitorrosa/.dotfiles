import { test } from "node:test";
import assert from "node:assert/strict";

import { taskMetrics } from "../src/metrics.js";

test("taskMetrics summarizes the attempt log by outcome and keeps the last entry", () => {
  const task = {
    id: "t-1",
    status: "running",
    attempt_log: [
      { attempt: 1, at: 10, session_id: "s1", outcome: "released" },
      { attempt: 2, at: 20, session_id: "s2", outcome: null },
    ],
  };

  const metrics = taskMetrics(task, 30);
  assert.equal(metrics.attempt_log.count, 2);
  assert.deepEqual(metrics.attempt_log.by_outcome, { released: 1, open: 1 });
  assert.deepEqual(metrics.attempt_log.last, { attempt: 2, at: 20, session_id: "s2", outcome: null });
});

test("taskMetrics has an empty attempt summary when the log is absent", () => {
  const metrics = taskMetrics({ id: "t-2", status: "ready" }, 0);
  assert.deepEqual(metrics.attempt_log, { count: 0, by_outcome: {}, last: null });
});
