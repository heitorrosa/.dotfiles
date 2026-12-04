// Pure task constants and helpers: no store or state access.

export const STATUSES = [
  "queued",
  "ready",
  "dispatching",
  "running",
  "idle",
  "waiting",
  "blocked",
  "review",
  "done",
  "failed",
  "stalled",
  "dropped",
  "cancelled",
];

export const WORKSPACES = ["git", "read", "direct", "shadow"];

export const TERMINAL = new Set(["done", "failed", "dropped", "cancelled"]);
export const SLOT_STATUSES = new Set(["dispatching", "running"]);
// A child in any of these states still has work in flight and must keep its
// parent out of review.
export const LIVE_CHILD_STATUSES = new Set(["ready", "dispatching", "running", "waiting", "review"]);
export const MSG_TYPES = ["INFO", "ASK", "RESULT", "HOLD", "VETO"];

export function zeroMetrics(now) {
  return {
    msgs: { INFO: 0, ASK: 0, RESULT: 0, HOLD: 0, VETO: 0 },
    steps: 0,
    tool_calls: 0,
    tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 },
    cost: 0,
    stalls: 0,
    rounds: 0,
    last_event_at: now,
  };
}

// Every session ever bound to a task; survives release/resume/retry.
export function rememberSession(task, sessionId) {
  if (!Array.isArray(task.session_ids)) task.session_ids = [];
  const id = String(sessionId);
  if (task.session_ids.includes(id)) return;
  task.session_ids.push(id);
}

// Non-terminal direct children of a task, in board order.
export function childrenOf(state, id) {
  const order = (state && state.order) || [];
  const tasks = (state && state.tasks) || {};
  const parent = id == null ? null : String(id);
  const out = [];
  for (const childId of order) {
    const child = tasks[childId];
    if (!child || TERMINAL.has(child.status)) continue;
    if (child.parent_task_id != null && String(child.parent_task_id) === parent) out.push(child);
  }
  return out;
}

export function doneDeps(state, deps) {
  return (deps || []).every((id) => {
    const dep = state.tasks[id];
    return Boolean(dep) && dep.status === "done";
  });
}
