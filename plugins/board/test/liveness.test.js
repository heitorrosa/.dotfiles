// Lifecycle reconciliation: a live session is not dead, a gone one settles
// exactly once with an age, and a failing heartbeat never breaks the tick.
import assert from "node:assert/strict";
import { createLiveness } from "../src/liveness/index.js";

// A worker that keeps emitting events but never posts to the board is alive:
// the event heartbeat refreshes its seen clock, so no stall flag fires. Once
// the events stop, the silence is flagged after stall_board_ms.
{
  let clock = 1000;
  const task = { id: "t_live", status: "running", last_post_at: 0 };
  const transitions = [];
  const liveness = createLiveness({
    tasks: {
      get: async () => task,
      heartbeat: async (_root, _id, at) => {
        task.last_post_at = Math.max(Number(task.last_post_at) || 0, at);
        return task;
      },
      transition: async (_root, _id, status, patch = {}) => {
        transitions.push([status, patch.stall_kind]);
        Object.assign(task, { status, ...patch });
      },
    },
    config: {
      root: "root1",
      stall_board_ms: 500,
      stall_idle_ms: 100000,
      nudge_after_ms: 0,
      nudge_interval_ms: 0,
    },
    now: () => clock,
  });
  liveness.seed("ses_live", { taskId: "t_live", root: "root1", attached: true, status: "running" });
  clock = 2000;
  liveness.ingest({ type: "session.step.started", properties: { sessionID: "ses_live" } });
  let nudges = await liveness.tick();
  assert.equal(nudges.length, 0, "a live session must not be flagged");
  assert.equal(task.status, "running");
  assert.deepEqual(transitions, []);

  clock = 4000; // no events for 2s > stall_board_ms
  nudges = await liveness.tick();
  assert.equal(nudges.length, 1);
  assert.equal(nudges[0].kind, "UNREPORTED");
}

// A session that ended without a RESULT settles once, with the age in the
// patch. A stale `tasks.get` that still reports running must not re-settle it.
{
  let clock = 1000;
  const transitions = [];
  const task = { id: "t_gone", status: "running", last_post_at: 0 };
  const liveness = createLiveness({
    tasks: {
      get: async () => ({ ...task, status: "running" }),
      transition: async (_root, _id, status, patch = {}) => {
        transitions.push([status, patch.stall_kind, patch.unreported_ms]);
        Object.assign(task, { status, ...patch });
      },
    },
    config: { root: "root1", stall_idle_ms: 1000, stall_board_ms: 100000 },
    now: () => clock,
  });
  liveness.seed("ses_gone", { taskId: "t_gone", root: "root1", attached: true, status: "running" });
  liveness.ingest({ type: "session.execution.failed", properties: { sessionID: "ses_gone" } });
  clock = 3000;
  await liveness.tick();
  await liveness.tick();
  assert.equal(transitions.length, 1, "settlement must happen exactly once");
  assert.deepEqual(transitions[0], ["stalled", "no_result", 2000]);
}

// An idle-but-open session without a RESULT is NO_PROGRESS (it can still act),
// not UNREPORTED.
{
  let clock = 1000;
  const task = { id: "t_idle_np", status: "running", last_post_at: 0 };
  const liveness = createLiveness({
    tasks: {
      get: async () => task,
      heartbeat: async (_root, _id, at) => {
        task.last_post_at = Math.max(Number(task.last_post_at) || 0, at);
        return task;
      },
      transition: async (_root, _id, status, patch = {}) => Object.assign(task, { status, ...patch }),
    },
    config: {
      root: "root1",
      stall_board_ms: 500,
      stall_idle_ms: 100000,
      nudge_after_ms: 0,
      nudge_interval_ms: 0,
    },
    now: () => clock,
  });
  liveness.seed("ses_np", { taskId: "t_idle_np", root: "root1", attached: true, status: "running" });
  clock = 2000;
  liveness.ingest({ type: "session.idle", properties: { sessionID: "ses_np" } });
  clock = 4000;
  const nudges = await liveness.tick();
  assert.equal(nudges.length, 1);
  assert.equal(nudges[0].kind, "NO_PROGRESS");
}

// A throwing heartbeat is swallowed: the tick still reconciles the ended lane.
{
  let clock = 1000;
  const transitions = [];
  const task = { id: "t_hb_fail", status: "running", last_post_at: 0 };
  const liveness = createLiveness({
    tasks: {
      get: async () => task,
      heartbeat: async () => {
        throw new Error("heartbeat down");
      },
      transition: async (_root, _id, status, patch = {}) => {
        transitions.push([status, patch.stall_kind]);
        Object.assign(task, { status, ...patch });
      },
    },
    config: { root: "root1", stall_idle_ms: 1000, stall_board_ms: 100000 },
    now: () => clock,
  });
  liveness.seed("ses_hb_fail", { taskId: "t_hb_fail", root: "root1", attached: true, status: "running" });
  clock = 2000;
  liveness.ingest({ type: "session.tool.called", properties: { sessionID: "ses_hb_fail", tool: "board_read" } });
  liveness.ingest({ type: "session.execution.succeeded", properties: { sessionID: "ses_hb_fail" } });
  clock = 4000;
  await liveness.tick();
  assert.deepEqual(transitions, [["stalled", "no_result"]]);
}

console.log("liveness lifecycle: 4 blocks pass");
