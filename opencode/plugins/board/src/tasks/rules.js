// Pure task constants and helpers: no store or state access.

import { sanitize, worktreeIdFor } from "../ids.js";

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

export const REVIEW_STATES = ["none", "requested", "active", "verdict_sent", "rework"];
export const REVIEW_MODES = ["none", "self", "subagent"];

export const TERMINAL = new Set(["done", "failed", "dropped", "cancelled"]);

// One key is one worktree: tasks sharing a key resolve to the same id/path.
export const WORKTREE_KEY_MAX = 64;
export const ROLE_MAX = 64;

export function normalizeWorktreeKey(value) {
  const raw = value == null ? "" : String(value).trim();
  if (!raw) return null;
  return sanitize(raw, WORKTREE_KEY_MAX);
}

// Role is metadata only: it never changes admission, slots, or the worktree.
export function normalizeRole(value) {
  const raw = value == null ? "" : String(value).trim();
  return raw ? raw.slice(0, ROLE_MAX) : null;
}

// The worktree id a task resolves to: its claimed worktree, else its key, else
// the legacy per-task id.
export function worktreeIdOf(task, fallbackTaskId = null) {
  if (task && task.worktree && task.worktree.id) return String(task.worktree.id);
  if (task && task.worktree_key) return worktreeIdFor(task.worktree_key);
  if (task && task.id) return worktreeIdFor(task.id);
  return fallbackTaskId == null ? null : worktreeIdFor(fallbackTaskId);
}

// Every worktree id a task's header may carry: the current (key-derived) one
// and the legacy per-task one, so old [task;wt-task] headers still admit.
export function headerWorktreeIds(task) {
  if (!task) return [];
  const ids = [];
  const current = worktreeIdOf(task);
  if (current) ids.push(current);
  const legacy = worktreeIdFor(task.id);
  if (!ids.includes(legacy)) ids.push(legacy);
  return ids;
}

// Non-terminal tasks sharing a worktree with `task`: the same claimed path, or
// the same worktree_key before either has claimed.
export function liveWorktreeSiblings(state, task) {
  const order = (state && state.order) || [];
  const tasks = (state && state.tasks) || {};
  const self = task && task.id != null ? String(task.id) : null;
  const key = task && task.worktree_key ? String(task.worktree_key) : null;
  const pathOf = (t) =>
    t && t.worktree && t.worktree.path && !t.worktree.removed ? String(t.worktree.path) : null;
  const path = pathOf(task);
  const out = [];
  for (const id of order) {
    const other = tasks[id];
    if (!other || String(other.id) === self) continue;
    if (TERMINAL.has(other.status)) continue;
    const sameKey = key !== null && other.worktree_key != null && String(other.worktree_key) === key;
    const otherPath = pathOf(other);
    const samePath = path !== null && otherPath !== null && otherPath === path;
    if (sameKey || samePath) out.push(other);
  }
  return out;
}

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

/**
 * Backfill the review model fields on every task. Idempotent; unknown
 * review_state/review_mode values fall back to "none".
 */
export function applyReviewDefaults(task) {
  if (!task || typeof task !== "object") return task;
  if (!REVIEW_STATES.includes(task.review_state)) task.review_state = "none";
  if (task.reviewer_session_id === undefined) task.reviewer_session_id = null;
  if (!Array.isArray(task.reviewer_session_ids)) task.reviewer_session_ids = [];
  const round = Number(task.review_round);
  task.review_round = Number.isFinite(round) && round >= 0 ? Math.floor(round) : 0;
  for (const key of ["review_requested_at", "review_started_at", "review_deadline_at"]) {
    if (task[key] === undefined) task[key] = null;
  }
  if (!REVIEW_MODES.includes(task.review_mode)) task.review_mode = "none";
  return task;
}

function pushSeat(source, sessionId) {
  if (sessionId == null || sessionId === "") return;
  const id = String(sessionId);
  if (!source.reviewer_session_ids.includes(id)) source.reviewer_session_ids.push(id);
}

/**
 * Fold legacy kind=review rows into the seat of the task under review. A
 * review row is never kept as a live task: after its reviewer seat is merged
 * it is cancelled, and a review row with no surviving source is cancelled too.
 * Never creates a row. Runs only on non-terminal rows, so it is idempotent.
 */
export function migrateLegacyReviews(state) {
  if (!state || !state.tasks || !Array.isArray(state.order)) return state;
  for (const id of state.order) {
    const task = state.tasks[id];
    if (!task || task.kind !== "review") continue;
    if (TERMINAL.has(task.status)) continue;

    const sourceId = task.review_of != null ? String(task.review_of) : null;
    const source = sourceId ? state.tasks[sourceId] : null;
    if (source && source !== task) {
      applyReviewDefaults(source);
      pushSeat(source, task.session_id);
      for (const sid of Array.isArray(task.session_ids) ? task.session_ids : []) pushSeat(source, sid);

      const started = Boolean(task.started_at) || ["dispatching", "running", "idle", "waiting"].includes(task.status);
      const wanted = started ? "active" : "requested";
      const current = source.review_state;
      if (current === "none" || current === "requested") source.review_state = wanted;
      if (source.reviewer_session_id == null && task.session_id != null) {
        source.reviewer_session_id = String(task.session_id);
      }
      if (source.review_requested_at == null) {
        source.review_requested_at = task.created_at != null ? task.created_at : task.review_requested_at ?? null;
      }
      if (started && source.review_started_at == null) {
        source.review_started_at = task.started_at != null ? task.started_at : task.review_started_at ?? null;
      }
      if (source.review_deadline_at == null) {
        source.review_deadline_at = task.deadline_at != null ? task.deadline_at : task.review_deadline_at ?? null;
      }
      const legacyRound = Number(task.review_round ?? task.rounds);
      if (Number.isFinite(legacyRound) && legacyRound > source.review_round) {
        source.review_round = Math.floor(legacyRound);
      }
      if (source.review_mode === "none" && REVIEW_MODES.includes(task.review_mode) && task.review_mode !== "none") {
        source.review_mode = task.review_mode;
      }
    }
    task.status = "cancelled";
  }
  return state;
}

export function doneDeps(state, deps) {
  return (deps || []).every((id) => {
    const dep = state.tasks[id];
    return Boolean(dep) && dep.status === "done";
  });
}

/**
 * True when giving task `taskId` the dependencies `deps` would close a cycle:
 * a dep (or anything it depends on, transitively) already reaches taskId.
 * Missing dep tasks are ignored; they cannot close a cycle on their own.
 */
export function wouldCycle(state, taskId, deps) {
  const target = String(taskId);
  const seen = new Set();
  const stack = (deps || []).map(String);
  while (stack.length) {
    const id = stack.pop();
    if (id === target) return true;
    if (seen.has(id)) continue;
    seen.add(id);
    const task = state.tasks[id];
    if (!task || !Array.isArray(task.deps)) continue;
    for (const next of task.deps) stack.push(String(next));
  }
  return false;
}

/** Open a dispatch attempt: { attempt, at, session_id, outcome: null }. */
export function openAttempt(task, { at, session_id = null } = {}) {
  if (!Array.isArray(task.attempt_log)) task.attempt_log = [];
  const entry = {
    attempt: (Number(task.attempts) || 0) + 1,
    at,
    session_id: session_id == null ? null : String(session_id),
    outcome: null,
  };
  task.attempt_log.push(entry);
  return entry;
}

/** Fill session_id on the newest open attempt, if it is still empty. */
export function bindAttempt(task, sessionId) {
  if (sessionId == null) return null;
  const log = Array.isArray(task.attempt_log) ? task.attempt_log : [];
  for (let i = log.length - 1; i >= 0; i -= 1) {
    const entry = log[i];
    if (!entry || entry.outcome != null) continue;
    if (entry.session_id == null) entry.session_id = String(sessionId);
    return entry;
  }
  return null;
}

/** Close the newest open attempt with `outcome`. No-op when none is open. */
export function closeAttempt(task, outcome) {
  const log = Array.isArray(task.attempt_log) ? task.attempt_log : [];
  for (let i = log.length - 1; i >= 0; i -= 1) {
    const entry = log[i];
    if (!entry || entry.outcome != null) continue;
    entry.outcome = String(outcome);
    return entry;
  }
  return null;
}

/** Compact view of a task's attempt log: counts per outcome plus the last entry. */
export function attemptSummary(task) {
  const log = Array.isArray(task && task.attempt_log) ? task.attempt_log : [];
  const by_outcome = {};
  for (const entry of log) {
    const outcome = entry && entry.outcome != null ? String(entry.outcome) : "open";
    by_outcome[outcome] = (by_outcome[outcome] || 0) + 1;
  }
  return {
    count: log.length,
    by_outcome,
    last: log.length ? { ...log[log.length - 1] } : null,
  };
}
