// Reviewer seat: read-only attach, role-aware session lookup, dispatch routing.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { attachReviewerSession } from "../src/host/binding.js";
import { readBind } from "../src/tools/context.js";
import { createAdmission, prunePending, takePendingForParent } from "../src/admission/index.js";
import { registerHooks, isReviewerSubagent } from "../src/hooks.js";

function memoryStore() {
  const files = {};
  return {
    files,
    boardPath: (id) => "C:/tmp/" + id + ".json",
    readJson: (p, d) => (p in files ? files[p] : d),
    writeJsonAtomic: (p, value) => {
      files[p] = value;
    },
  };
}

function taskRow(over = {}) {
  return {
    id: "t-1",
    root: "root1",
    status: "review",
    review_state: "requested",
    review_round: 1,
    reviewer_session_id: null,
    reviewer_session_ids: [],
    session_id: "ses-worker",
    attached: true,
    worktree: { id: "wt-t-1", path: "C:/wt" },
    ...over,
  };
}

function seatHarness(over = {}) {
  const state = { row: taskRow(over), updates: [], moves: [], claims: [], attaches: [] };
  const tasks = {
    get: () => state.row,
    transition: (root, id, status, patch) => {
      state.row = { ...state.row, ...patch, status };
      return state.row;
    },
    attach: (...a) => state.attaches.push(a),
    claim: (...a) => state.claims.push(a),
  };
  const ctx = {
    session: {
      update: async (arg) => state.updates.push(arg),
      move: async (arg) => state.moves.push(arg),
    },
  };
  return { state, deps: { ctx, store: memoryStore(), tasks } };
}

beforeEach(() => {
  delete globalThis.__BOARD_HOOKS_LIVE__;
  prunePending();
});

test("reviewer seat: read-only attach, bind written, no move/claim/session rename", async () => {
  const { state, deps } = seatHarness();
  const res = await attachReviewerSession(deps, { root: "root1", taskId: "t-1", sessionID: "ses-rev" });

  assert.equal(res.ok, true, res.error);
  assert.equal(res.role, "reviewer");
  assert.equal(state.updates.length, 1);
  const perms = state.updates[0].permissions;
  assert.ok(perms.some((r) => r.action === "edit" && r.effect === "deny"));
  assert.ok(perms.some((r) => r.action === "write" && r.effect === "deny"));
  assert.ok(perms.some((r) => r.action === "read" && r.effect === "allow"));
  assert.equal(state.moves.length, 0, "reviewer attach must not move the session");
  assert.equal(state.claims.length, 0, "reviewer attach must not claim a worktree");
  assert.equal(state.attaches.length, 0, "reviewer attach must not attach as worker");
  assert.equal(state.row.session_id, "ses-worker", "worker session id is untouched");
  assert.equal(state.row.reviewer_session_id, "ses-rev");
  assert.equal(state.row.review_state, "active");
  assert.deepEqual(state.row.reviewer_session_ids, ["ses-rev"]);
  assert.equal(readBind(deps.store)["ses-rev"], "root1");
});

test("reviewer seat: same reviewer is idempotent, a second live reviewer is refused", async () => {
  const { state, deps } = seatHarness();
  const opts = { root: "root1", taskId: "t-1", sessionID: "ses-rev" };
  const first = await attachReviewerSession(deps, opts);
  const again = await attachReviewerSession(deps, opts);
  assert.equal(first.ok, true);
  assert.equal(again.ok, true);
  assert.equal(again.already, true);
  assert.equal(state.row.reviewer_session_id, "ses-rev");

  const other = await attachReviewerSession(deps, { ...opts, sessionID: "ses-rev2" });
  assert.equal(other.ok, false);
  assert.match(other.error, /already has a reviewer/);
  assert.equal(state.row.reviewer_session_id, "ses-rev");
});

test("reviewer seat: requires status review", async () => {
  const { deps } = seatHarness({ status: "running" });
  const res = await attachReviewerSession(deps, { root: "root1", taskId: "t-1", sessionID: "ses-rev" });
  assert.equal(res.ok, false);
  assert.match(res.error, /status to be review/);
});

test("reviewer seat: self-review is refused for the task's worker session", async () => {
  const { state, deps } = seatHarness();
  const res = await attachReviewerSession(deps, { root: "root1", taskId: "t-1", sessionID: "ses-worker" });
  assert.equal(res.ok, false);
  assert.match(res.error, /Self-review refused/);
  assert.match(res.error, /ses-worker/);
  assert.equal(state.updates.length, 0, "a refused seat must not change permissions");
  assert.equal(state.row.reviewer_session_id, null);
  assert.equal(state.row.review_state, "requested");
  assert.deepEqual(readBind(deps.store), {});
});

test("reviewer seat: self-review is refused for a session from an earlier attempt", async () => {
  const { state, deps } = seatHarness({ session_id: "ses-worker", session_ids: ["ses-worker", "ses-retry"] });
  const res = await attachReviewerSession(deps, { root: "root1", taskId: "t-1", sessionID: "ses-retry" });
  assert.equal(res.ok, false);
  assert.match(res.error, /Self-review refused/);
  assert.equal(state.updates.length, 0);
  assert.equal(state.row.reviewer_session_id, null);
});

test("isReviewerSubagent reads input.agent, not the dispatcher event.agent", () => {
  assert.equal(
    isReviewerSubagent({ tool: "subagent", agent: "main", input: { agent: "reviewer" } }),
    true,
  );
  assert.equal(isReviewerSubagent({ tool: "subagent", agent: "reviewer", input: {} }), false);
  assert.equal(isReviewerSubagent({ tool: "bash", input: { agent: "reviewer" } }), false);
});

test("admission: reviewer subagent sets a reviewer pending seat, no worker admit", async () => {
  let admitted = 0;
  const tasks = {
    get: () => taskRow(),
    admit: async () => {
      admitted += 1;
      return { ok: true };
    },
  };
  const admission = createAdmission({ config: { root: "root1" }, store: memoryStore(), tasks });
  const verdict = await admission.beforeTool({
    tool: "subagent",
    sessionID: "ses-main",
    input: { agent: "reviewer", prompt: "[t-1;wt-t-1] review this" },
  });
  assert.equal(verdict && verdict.reviewer, true);
  assert.equal(admitted, 0, "a reviewer dispatch must not admit a worker");
  const pending = takePendingForParent("ses-main");
  assert.equal(pending.role, "reviewer");
  assert.equal(pending.taskId, "t-1");
});

test("admission: reviewer dispatch refuses a task not in review", async () => {
  const tasks = { get: () => taskRow({ status: "running" }) };
  const admission = createAdmission({ config: { root: "root1" }, store: memoryStore(), tasks });
  const verdict = await admission.beforeTool({
    tool: "subagent",
    sessionID: "ses-main",
    input: { agent: "reviewer", prompt: "[t-1;wt-t-1] review this" },
  });
  assert.equal(verdict.block, true);
  assert.match(verdict.content, /requires a task in review/);
});

function hookHarness(tasksList, seen) {
  const hookFns = {};
  const ctx = {
    tool: { hook: async (name, fn) => ((hookFns[name] = fn), { dispose: async () => {} }) },
    session: { hook: async () => ({ dispose: async () => {} }), get: async () => null },
    event: { subscribe: async function* () {} },
  };
  const deps = {
    config: { root: "root1" },
    store: memoryStore(),
    tasks: {
      list: () => tasksList,
      get: (root, id) => tasksList.find((t) => t.id === id) || null,
      transition: (root, id, status, patch) => {
        const row = tasksList.find((t) => t.id === id);
        Object.assign(row, patch, { status });
        return row;
      },
    },
    liveness: { ingest() {}, seed() {}, snapshot: () => null, onSessionIdle: async () => {} },
    admission: { beforeTool: async () => {}, afterTool: async () => {} },
    reviewGate: {
      beforeTool: (event, data) => {
        seen.push(data);
      },
      afterTool() {},
    },
    statusGate: { beforeTool: () => {}, afterTool: () => false, dispose() {} },
    wake: async () => {},
    importAdmission: async () => ({ createAdmission: () => deps.admission }),
    log: () => {},
    rootsFromStore: () => [],
    resolveRootSync: () => "root1",
    toolError: class extends Error {},
  };
  return { ctx, deps, hookFns };
}

test("taskForSessionID: worker and reviewer roles are distinguishable", async () => {
  const seen = [];
  const tasksList = [
    taskRow({ id: "t-worker", session_id: "ses-w", reviewer_session_id: null }),
    taskRow({ id: "t-review", session_id: "ses-other", reviewer_session_id: "ses-r" }),
  ];
  const { ctx, deps, hookFns } = hookHarness(tasksList, seen);
  await registerHooks(ctx, deps);
  await hookFns["execute.before"]({ tool: "read", sessionID: "ses-w", input: {} });
  await hookFns["execute.before"]({ tool: "read", sessionID: "ses-r", input: {} });
  assert.equal(seen[0].role, "worker");
  assert.equal(seen[0].task.id, "t-worker");
  assert.equal(seen[1].role, "reviewer");
  assert.equal(seen[1].task.id, "t-review");
});

test("execute.after: a reviewer subagent result seats the child as reviewer", async () => {
  const seen = [];
  const tasksList = [taskRow({ id: "t-1", session_id: "ses-worker", reviewer_session_id: null })];
  const { ctx, deps, hookFns } = hookHarness(tasksList, seen);
  const updates = [];
  ctx.session.update = async (arg) => updates.push(arg);
  await registerHooks(ctx, deps);
  await hookFns["execute.after"]({
    tool: "subagent",
    sessionID: "ses-main",
    status: "completed",
    input: { agent: "reviewer", prompt: "[t-1;wt-t-1] review this" },
    result: { content: "child ses_rev" },
  });
  assert.equal(tasksList[0].reviewer_session_id, "ses_rev");
  assert.equal(tasksList[0].session_id, "ses-worker");
  assert.equal(updates.length, 1);
});
