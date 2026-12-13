// The idle transition must fire for subagents, whose completion arrives as
// session.status(idle) or session.execution.<outcome>, not session.idle.
import assert from "node:assert/strict";
import fs from "node:fs";
import { createLiveness } from "../src/liveness/index.js";

// ingest: session.status idle marks the lane idle (data.status.type path)
{
  let clock = 1000;
  const liveness = createLiveness({ now: () => clock });
  liveness.ingest({ type: "session.status", data: { sessionID: "ses_a", status: { type: "idle" } } });
  assert.equal(liveness.snapshot("ses_a").idleAt, 1000);
}

// ingest: properties.status.type path, and non-idle statuses are ignored
{
  let clock = 1000;
  const liveness = createLiveness({ now: () => clock });
  liveness.ingest({ type: "session.status", properties: { sessionID: "ses_b", status: { type: "active" } } });
  assert.equal(liveness.snapshot("ses_b").idleAt, 0);
  clock = 2000;
  liveness.ingest({ type: "session.status", properties: { sessionID: "ses_b", status: { type: "idle" } } });
  assert.equal(liveness.snapshot("ses_b").idleAt, 2000);
  clock = 3000;
  liveness.ingest({ type: "session.idle", properties: { sessionID: "ses_b" } });
  assert.equal(liveness.snapshot("ses_b").idleAt, 3000);
}

// A worker whose host-reported session ended without a RESULT settles as
// stalled/no_result after stall_idle_ms, not as review on the ended event.
{
  let clock = 1000;
  const transitions = [];
  const task = { id: "t_end", status: "running", last_post_at: 0 };
  const liveness = createLiveness({
    store: { readBoard: async () => ({ messages: [] }), readTasks: () => ({ order: ["t_end"], tasks: { t_end: task } }) },
    tasks: {
      get: async () => task,
      transition: async (_root, id, status, patch = {}) => {
        transitions.push([id, status, patch.stall_kind]);
        Object.assign(task, { status, ...patch });
      },
    },
    config: { root: "root1", stall_idle_ms: 1000, no_message_quiet_ms: 0 },
    now: () => clock,
  });
  liveness.seed("ses_end", { taskId: "t_end", root: "root1", attached: true, status: "running" });
  liveness.ingest({ type: "session.execution.succeeded", properties: { sessionID: "ses_end" } });
  await liveness.onSessionIdle("ses_end");
  assert.equal(task.status, "running", "an ended worker without RESULT must not jump to review");
  clock = 3000;
  await liveness.tick();
  assert.equal(task.status, "stalled");
  assert.equal(task.stall_kind, "no_result");
  assert.deepEqual(transitions, [["t_end", "stalled", "no_result"]]);
}

// A worker that posted RESULT still moves running -> review, even when the host
// also reports the session ended.
{
  let clock = 1000;
  const task = { id: "t_res", status: "running", last_post_at: 0 };
  const liveness = createLiveness({
    store: {
      readBoard: async () => ({
        messages: [{ task_id: "t_res", from: "ses_res", body: "[t_res;wt-t_res] RESULT: done", ts: 900, seq: 1 }],
      }),
    },
    tasks: {
      get: async () => task,
      transition: async (_root, _id, status, patch = {}) => Object.assign(task, { status, ...patch }),
    },
    config: { root: "root1" },
    now: () => clock,
  });
  liveness.seed("ses_res", { taskId: "t_res", root: "root1", attached: true, status: "running" });
  liveness.ingest({ type: "session.execution.succeeded", properties: { sessionID: "ses_res" } });
  await liveness.onSessionIdle("ses_res");
  assert.equal(task.status, "review");
}

// Heartbeat: a board tool call from a task-bound session stamps the task's
// seen clock without changing its status.
{
  let clock = 1000;
  const heartbeats = [];
  const task = { id: "t_hb", status: "running", last_post_at: 0 };
  const liveness = createLiveness({
    tasks: {
      get: async () => task,
      heartbeat: async (_root, _id, at) => {
        heartbeats.push(at);
        task.last_post_at = at;
        return task;
      },
      transition: async () => task,
    },
    config: { root: "root1" },
    now: () => clock,
  });
  liveness.seed("ses_hb", { taskId: "t_hb", root: "root1", attached: true, status: "running" });
  clock = 2000;
  liveness.ingest({ type: "session.tool.called", properties: { sessionID: "ses_hb", tool: "board_read" } });
  await liveness.tick();
  assert.deepEqual(heartbeats, [2000]);
  assert.equal(task.status, "running");
}

// A plain idle event (no ended lifecycle event) still stalls as before once the
// lane has been idle past stall_idle_ms.
{
  let clock = 1000;
  const task = { id: "t_idle", status: "idle" };
  const liveness = createLiveness({
    tasks: {
      get: async () => task,
      transition: async (_root, _id, status, patch = {}) => Object.assign(task, { status, ...patch }),
    },
    config: { root: "root1", stall_idle_ms: 500 },
    now: () => clock,
  });
  liveness.seed("ses_idle", { taskId: "t_idle", root: "root1", status: "idle" });
  clock = 2000;
  await liveness.tick();
  assert.equal(task.status, "stalled");
  assert.equal(task.stall_kind, "crashed");
}

// index.js: the terminal events must reach onSessionIdle
const indexSource = fs.readFileSync(new URL("../src/index.js", import.meta.url), "utf8");
assert.match(indexSource, /type === "session\.status" && statusType === "idle"/);
assert.match(indexSource, /data\.status\.type/);
for (const outcome of ["succeeded", "failed", "interrupted"]) {
  assert.match(indexSource, new RegExp(`type === "session\\.execution\\.${outcome}"`), outcome);
}

console.log("liveness idle triggers: 3 ingest cases, 5 trigger assertions pass");
