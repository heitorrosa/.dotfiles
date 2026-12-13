// Lane 2 transition tests: RESULT -> review, verdict, review timeout.
import test from "node:test";
import assert from "node:assert/strict";

process.env.OPENCODE_BOARD_ROOT = "review-transitions-test";
const { boardPostTool, resultReviewPlan, reviewTimeoutMs } = await import("../src/tools/board.js");
const { taskAttachTool, taskVerdictTool } = await import("../src/tools/tasks.js");
const { tick } = await import("../src/liveness/tick.js");

function fakeTasks(initial) {
  const rows = new Map(initial.map((task) => [task.id, { ...task }]));
  const calls = [];
  return {
    rows,
    calls,
    get(_root, id) {
      return rows.get(id) || null;
    },
    list(_root, filter = {}) {
      let out = [...rows.values()];
      if (filter.status) out = out.filter((task) => task.status === filter.status);
      return out.map((task) => ({ ...task }));
    },
    async addPost(_root, id, post) {
      calls.push(["addPost", id, post]);
    },
    async transition(_root, id, status, patch) {
      calls.push(["transition", id, status, patch]);
      const task = rows.get(id);
      if (!task) return null;
      Object.assign(task, patch, { status });
      return { ...task };
    },
    async promoteReady() {
      calls.push(["promoteReady"]);
    },
  };
}

function boardDeps(tasks) {
  const state = { board: null };
  return {
    state,
    config: { review_timeout_ms: 1000 },
    ctx: {},
    tasks,
    store: {
      readBoard() {
        return state.board;
      },
      writeBoard(_root, board) {
        state.board = board;
      },
      async withLock(_root, fn) {
        return fn();
      },
      readBind() {
        return {};
      },
      writeBind() {},
    },
  };
}

function workerTask(extra = {}) {
  return {
    id: "t1",
    session_id: "w1",
    status: "running",
    review_mode: "subagent",
    review_state: "none",
    review_round: 0,
    reviewer_session_id: null,
    reviewer_session_ids: [],
    attempts: 2,
    header: "[t1;wt-t1]",
    created_by: "main",
    ...extra,
  };
}

test("RESULT from the worker parks the task in requested review", async () => {
  const tasks = fakeTasks([workerTask()]);
  const deps = boardDeps(tasks);
  const tool = boardPostTool(deps, () => false);
  const at = Date.now();
  const out = await tool.execute(
    { to: "main", type: "RESULT", body: "[t1;wt-t1] RESULT: done" },
    { sessionID: "w1", messageID: "m1" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "review");
  assert.equal(task.review_state, "requested");
  assert.equal(task.review_round, 1);
  assert.equal(task.reviewer_session_id, null);
  assert.ok(task.review_deadline_at >= at + 900 && task.review_deadline_at <= at + 5000);
});

test("a second RESULT appends the message but changes no review field", async () => {
  const tasks = fakeTasks([workerTask()]);
  const deps = boardDeps(tasks);
  const tool = boardPostTool(deps, () => false);
  await tool.execute({ to: "main", type: "RESULT", body: "[t1;wt-t1] RESULT: first" }, { sessionID: "w1", messageID: "m1" });
  const afterFirst = { ...tasks.rows.get("t1") };
  await tool.execute({ to: "main", type: "RESULT", body: "[t1;wt-t1] RESULT: again" }, { sessionID: "w1", messageID: "m2" });
  assert.equal(deps.state.board.messages.length, 2);
  assert.deepEqual(tasks.rows.get("t1"), afterFirst);
});

test("a reviewer RESULT never transitions the task", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1 }),
  ]);
  const deps = boardDeps(tasks);
  const tool = boardPostTool(deps, () => false);
  await tool.execute({ to: "main", type: "RESULT", body: "[t1;wt-t1] RESULT: looked fine" }, { sessionID: "rev1", messageID: "m1" });
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "review");
  assert.equal(task.review_state, "active");
  assert.equal(task.review_round, 1);
});

test("resultReviewPlan: worker only, active status only", () => {
  const task = workerTask();
  assert.ok(resultReviewPlan(task, "w1", 5000, {}));
  assert.equal(resultReviewPlan(task, "someone-else", 5000, {}), null);
  assert.equal(resultReviewPlan(workerTask({ status: "review" }), "w1", 5000, {}), null);
  assert.equal(resultReviewPlan(workerTask({ status: "done" }), "w1", 5000, {}), null);
  assert.equal(reviewTimeoutMs({ review_timeout_ms: 42 }), 42);
  assert.equal(reviewTimeoutMs({}), 30 * 60 * 1000);
});

test("verdict done from the reviewer seat closes the task", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1, attempts: 2 }),
  ]);
  const deps = {
    ctx: {},
    config: {},
    tasks,
    store: { isCallerAuthorized: () => false },
  };
  const tool = taskVerdictTool(deps);
  const out = await tool.execute(
    { task_id: "t1", verdict: "done", evidence: "tests pass" },
    { sessionID: "rev1" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "done");
  assert.equal(task.review_state, "none");
  assert.equal(task.reviewer_session_id, null);
  assert.equal(task.attempts, 2);
  assert.ok(tasks.calls.some((call) => call[0] === "promoteReady"));
});

test("a done verdict leaves no review state on the closed task", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "requested", reviewer_session_id: null, review_round: 1 }),
  ]);
  const deps = { ctx: {}, config: {}, tasks, store: { isCallerAuthorized: () => true } };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t1", verdict: "done", evidence: "self-reviewed" },
    { sessionID: "main-c" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "done");
  assert.equal(task.review_state, "none");
});

test("verdict rework promotes ready, clears the seat, attempts unchanged", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1, attempts: 2 }),
  ]);
  const deps = { ctx: {}, config: {}, tasks, store: { isCallerAuthorized: () => false } };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t1", verdict: "rework", evidence: "fix it" },
    { sessionID: "rev1" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "ready");
  assert.equal(task.review_state, "rework");
  assert.equal(task.review_round, 2);
  assert.equal(task.reviewer_session_id, null);
  assert.equal(task.session_id, null);
  assert.equal(task.attempts, 2);
});

test("a non-reviewer cannot verdict", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1 }),
  ]);
  const deps = { ctx: {}, config: {}, tasks, store: { isCallerAuthorized: () => false } };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t1", verdict: "done", evidence: "trust me" },
    { sessionID: "w1" },
  );
  assert.match(JSON.parse(out.content).message, /reviewer/);
});

test("reviewer attach takes the seat and binds without touching worker fields", async () => {
  const tasks = fakeTasks([
    workerTask({
      status: "review",
      review_state: "requested",
      review_round: 1,
      worktree: { id: "wt-t1", path: "C:/wt" },
      attached: true,
    }),
  ]);
  const binds = {};
  const deps = {
    ctx: { session: { update() {} } },
    config: { review_timeout_ms: 5000 },
    tasks,
    store: {
      boardPath: () => "C:/tmp/review-transitions/board.json",
      readJson() {
        return binds;
      },
      writeJsonAtomic(_path, next) {
        Object.assign(binds, next);
      },
      isCallerAuthorized: () => false,
    },
  };
  const out = await taskAttachTool(deps).execute({ header: "[t1;wt-t1]", role: "reviewer" }, { sessionID: "rev1" });
  assert.ok(!JSON.parse(out.content).error, out.content);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "review");
  assert.equal(task.review_state, "active");
  assert.equal(task.reviewer_session_id, "rev1");
  assert.deepEqual(task.reviewer_session_ids, ["rev1"]);
  assert.equal(task.session_id, "w1");
  assert.equal(task.attached, true);
  assert.deepEqual(task.worktree, { id: "wt-t1", path: "C:/wt" });
  assert.equal(binds["rev1"], "review-transitions-test");

  const again = await taskAttachTool(deps).execute({ header: "[t1;wt-t1]", role: "reviewer" }, { sessionID: "rev2" });
  assert.match(JSON.parse(again.content).message, /already has a reviewer/);
});

test("reviewer attach refuses a task that is not in review", async () => {
  const tasks = fakeTasks([workerTask()]);
  const deps = {
    ctx: {},
    config: {},
    tasks,
    store: { readBind: () => ({}), writeBind() {}, isCallerAuthorized: () => false },
  };
  const out = await taskAttachTool(deps).execute({ header: "[t1;wt-t1]", role: "reviewer" }, { sessionID: "rev1" });
  assert.match(JSON.parse(out.content).message, /reviewer seat requires status review \(got running\)/);
});

test("reviewer attach refuses the task's own worker session (self-review)", async () => {
  const tasks = fakeTasks([
    workerTask({
      status: "review",
      review_state: "requested",
      review_round: 1,
      worktree: { id: "wt-t1", path: "C:/wt" },
      attached: true,
    }),
  ]);
  const binds = {};
  const deps = {
    ctx: { session: { update() {} } },
    config: {},
    tasks,
    store: {
      boardPath: () => "C:/tmp/review-transitions/board.json",
      readJson: () => binds,
      writeJsonAtomic(_path, next) {
        Object.assign(binds, next);
      },
      isCallerAuthorized: () => false,
    },
  };
  const out = await taskAttachTool(deps).execute({ header: "[t1;wt-t1]", role: "reviewer" }, { sessionID: "w1" });
  assert.match(JSON.parse(out.content).message, /Self-review refused/);
  assert.equal(tasks.rows.get("t1").reviewer_session_id, null);
  assert.deepEqual(binds, {});
});

test("a seated reviewer cannot verdict a different task", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1 }),
    workerTask({
      id: "t2",
      session_id: "w2",
      header: "[t2;wt-t2]",
      status: "review",
      review_state: "requested",
      reviewer_session_id: null,
      review_round: 1,
    }),
  ]);
  const deps = {
    ctx: {},
    config: {},
    tasks,
    store: { isCallerAuthorized: () => true, isSessionBoundToRoot: () => true },
  };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t2", verdict: "done", evidence: "not mine to judge" },
    { sessionID: "rev1" },
  );
  assert.match(JSON.parse(out.content).message, /Only the assigned reviewer/);
  assert.equal(tasks.rows.get("t2").status, "review");
});

function tickCtx(tasks, timestamp) {
  const record = {
    sessionID: "w1",
    taskId: "t1",
    root: "r1",
    attached: true,
    started_at: 0,
    last_event_at: 0,
    lastPostAt: 0,
    taskStatus: "review",
    idle_at: 0,
    fired: {},
  };
  const wakes = [];
  return {
    wakes,
    ctx: {
      cfg: { review_timeout_ms: 1000, review_wake: true, stall_idle_ms: 1e9, no_message_quiet_ms: 1e9 },
      sessions: new Map([["w1", record]]),
      state: { ticking: false, stopped: false },
      tasks,
      store: undefined,
      now: () => timestamp,
      rootOf: (r) => r.root || null,
      wake: async (target, text) => {
        wakes.push([target, text]);
      },
    },
  };
}

test("review timeout re-requests once and wakes main", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1, review_deadline_at: 1500 }),
  ]);
  const { ctx, wakes } = tickCtx(tasks, 2000);
  await tick(ctx);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "review");
  assert.equal(task.review_state, "requested");
  assert.equal(task.reviewer_session_id, null);
  assert.equal(task.review_round, 2);
  assert.equal(task.review_timeouts, 1);
  assert.equal(task.review_deadline_at, 3000);
  assert.ok(wakes.length >= 1);
});

test("the second review timeout stalls the task", async () => {
  const tasks = fakeTasks([
    workerTask({
      status: "review",
      review_state: "requested",
      review_round: 2,
      review_timeouts: 1,
      review_deadline_at: 1500,
    }),
  ]);
  const { ctx } = tickCtx(tasks, 2000);
  await tick(ctx);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "stalled");
  assert.equal(task.stall_kind, "review_timeout");
  assert.equal(task.review_timeouts, 2);
});

test("main is refused when a reviewer is seated", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1 }),
  ]);
  const deps = { ctx: {}, config: {}, tasks, store: { isCallerAuthorized: () => true } };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t1", verdict: "done", evidence: "ship it" },
    { sessionID: "main-a" },
  );
  const body = JSON.parse(out.content);
  assert.equal(out.isError, true);
  assert.match(body.message, /Only the assigned reviewer/);
  assert.equal(tasks.rows.get("t1").status, "review");
});

test("main may verdict when review is requested and no reviewer is seated", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "requested", reviewer_session_id: null, review_round: 1 }),
  ]);
  const deps = { ctx: {}, config: {}, tasks, store: { isCallerAuthorized: () => true } };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t1", verdict: "done", evidence: "self-reviewed" },
    { sessionID: "main-b" },
  );
  assert.ok(!JSON.parse(out.content).error, out.content);
  const task = tasks.rows.get("t1");
  assert.equal(task.status, "done");
  assert.equal(task.review_state, "none");
  assert.equal(task.reviewer_session_id, null);
});

test("a verdict refusal carries isError true", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_round: 1 }),
  ]);
  const deps = { ctx: {}, config: {}, tasks, store: { isCallerAuthorized: () => false } };
  const out = await taskVerdictTool(deps).execute(
    { task_id: "t1", verdict: "done", evidence: "" },
    { sessionID: "rev1" },
  );
  assert.equal(out.isError, true);
  assert.match(JSON.parse(out.content).message, /required/);
});

test("a live review deadline is left alone", async () => {
  const tasks = fakeTasks([
    workerTask({ status: "review", review_state: "active", reviewer_session_id: "rev1", review_deadline_at: 9000 }),
  ]);
  const { ctx } = tickCtx(tasks, 2000);
  await tick(ctx);
  assert.equal(tasks.rows.get("t1").status, "review");
  assert.equal(tasks.calls.filter((call) => call[0] === "transition").length, 0);
});
