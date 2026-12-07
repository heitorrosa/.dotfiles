// Review-wake policy checks.
//
// Liveness and admission are exercised with fake deps. The store default dir
// (~/.local/share/opencode/board) is intentional: it moved off the config dir
// so board hot reload cannot wipe live state; tests inject their own stores.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createLiveness } from "../src/liveness/index.js";
import { createAdmission } from "../src/admission/index.js";
import { resolveWakeTarget } from "../src/store.js";

const ROOT = "swarm-test";
const ready = (taskId) =>
  `[board] REVIEW READY ${taskId} mode=subagent. Create a reviewer task with parent_task_id=${taskId}.`;

function recordingWake({ throws = false } = {}) {
  const calls = [];
  const wake = async (target, text) => {
    calls.push({ target, text });
    if (throws) throw new Error("wake down");
  };
  return { wake, calls };
}

function admissionHarness({ throws = false } = {}) {
  const { wake, calls } = recordingWake({ throws });
  const transitions = [];
  const bound = [];
  const admission = createAdmission({
    config: { root: ROOT },
    tasks: {
      get: () => ({ id: "t-x", status: "running" }),
      transition: async (root, taskId, status) => {
        transitions.push({ root, taskId, status });
      },
      bindSession: async (root, taskId, sessionId) => {
        bound.push({ root, taskId, sessionId });
      },
    },
    wake,
  });
  const event = {
    tool: "subagent",
    status: "completed",
    input: { prompt: "[t-x;wt-t-x] do it" },
    result: { state: "completed", sessionID: "ses_x" },
  };
  return { admission, event, transitions, calls, bound };
}

test("admission: a completed run transitions the task to review and wakes REVIEW READY", async () => {
  const { admission, event, transitions, calls } = admissionHarness();

  await admission.afterTool(event);

  assert.deepEqual(transitions, [{ root: ROOT, taskId: "t-x", status: "review" }]);
  assert.deepEqual(calls, [{ target: ROOT, text: ready("t-x") }]);
});

test("admission: a throwing wake does not reject afterTool nor block the transition", async () => {
  const { admission, event, transitions } = admissionHarness({ throws: true });

  await assert.doesNotReject(() => admission.afterTool(event));

  assert.deepEqual(transitions, [{ root: ROOT, taskId: "t-x", status: "review" }]);
});

test("wake target: a board root resolves to the session bound to it", () => {
  assert.equal(resolveWakeTarget(ROOT, { bind: { ses_router: ROOT } }), "ses_router");
  assert.equal(resolveWakeTarget(ROOT, { bind: { ses_router: { root: ROOT } } }), "ses_router");
});

test("wake target: an unknown root stays null", () => {
  assert.equal(resolveWakeTarget(ROOT, { bind: { ses_router: "other-root" } }), null);
  assert.equal(resolveWakeTarget(ROOT, {}), null);
});

test("wake target: a task id still resolves through getTask", () => {
  const getTask = (root, id) => (root === ROOT && id === "t-x" ? { id: "t-x", session_id: "ses_worker" } : null);
  assert.equal(resolveWakeTarget("t-x", { roots: [ROOT], getTask }), "ses_worker");
});

test('wake target: "main" and "ALL" never resolve to a session', () => {
  const bind = { ses_router: ROOT };
  assert.equal(resolveWakeTarget("main", { bind }), null);
  assert.equal(resolveWakeTarget("ALL", { bind }), null);
});

function livenessHarness({ messages, task = { id: "t-x", status: "running" }, now = () => 10_000 } = {}) {
  const { wake, calls } = recordingWake();
  const transitions = [];
  const liveness = createLiveness({
    store: { readBoard: async () => ({ messages }) },
    tasks: {
      get: async () => task,
      transition: async (_root, id, status) => {
        transitions.push({ id, status });
      },
    },
    config: { root: ROOT, review_wake: true },
    wake,
    now,
  });
  liveness.seed("ses_x", {
    taskId: "t-x",
    root: ROOT,
    attached: true,
    status: task.status,
  });
  return { liveness, calls, transitions };
}

const resultMessage = { task_id: "t-x", from: "ses_x", body: "[t-x;wt-t-x] RESULT: done", ts: 9_000, seq: 1 };

test("liveness: a RESULT transition to review wakes REVIEW READY", async () => {
  const { liveness, calls, transitions } = livenessHarness({ messages: [resultMessage] });

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, [{ id: "t-x", status: "review" }]);
  assert.deepEqual(calls, [{ target: ROOT, text: ready("t-x") }]);
});

test("liveness: a done task with an old RESULT does not transition or wake", async () => {
  const { liveness, calls, transitions } = livenessHarness({
    messages: [resultMessage],
    task: { id: "t-x", status: "done" },
  });

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, []);
  assert.deepEqual(calls, []);
});

test("liveness: an idle lane with no posts wakes on review once it has been quiet", async () => {
  let t = 0;
  const { liveness, calls, transitions } = livenessHarness({ messages: [], now: () => t });
  t = 11_000;

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, [{ id: "t-x", status: "review" }]);
  assert.deepEqual(calls, [{ target: ROOT, text: ready("t-x") }]);
});

test("liveness: a freshly seeded lane is not sent to review on its first idle", async () => {
  const { liveness, calls, transitions } = livenessHarness({ messages: [] });

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, []);
  assert.deepEqual(calls, []);
});

test("liveness: a fresh no-message lane is not sent to review on its first idle", async () => {
  const { liveness, calls, transitions } = livenessHarness({ messages: [] });
  liveness.ingest({ type: "session.execution.started", properties: { sessionID: "ses_x" } });

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, []);
  assert.deepEqual(calls, []);
});

test("liveness: a no-message lane quiet for 11s does move to review", async () => {
  let t = 10_000;
  const { liveness, calls, transitions } = livenessHarness({ messages: [], now: () => t });
  liveness.ingest({ type: "session.execution.started", properties: { sessionID: "ses_x" } });
  t = 21_000;

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, [{ id: "t-x", status: "review" }]);
  assert.deepEqual(calls, [{ target: ROOT, text: ready("t-x") }]);
});

test("liveness: an ASK transition to waiting does not wake", async () => {
  const { liveness, calls, transitions } = livenessHarness({
    messages: [{ task_id: "t-x", from: "ses_x", body: "[t-x;wt-t-x] ASK: need a decision", ts: 9_000, seq: 1 }],
  });

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, [{ id: "t-x", status: "waiting" }]);
  assert.deepEqual(calls, []);
});

test("liveness: a dispatching lane staying idle does not wake", async () => {
  const { liveness, calls, transitions } = livenessHarness({
    messages: [{ task_id: "t-x", from: "ses_x", body: "[t-x;wt-t-x] STATUS: working", ts: 9_000, seq: 1 }],
    task: { id: "t-x", status: "dispatching" },
  });
  liveness.seed("ses_x", { taskId: "t-x", root: ROOT, attached: false, status: "dispatching" });

  await liveness.onSessionIdle("ses_x");

  assert.deepEqual(transitions, [{ id: "t-x", status: "idle" }]);
  assert.deepEqual(calls, []);
});
