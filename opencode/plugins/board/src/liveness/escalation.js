// Escalation, warn posts, persistence and synthetic nudge text.

import path from "node:path";
import { renderNudge } from "../digest.js";
import { reviewWakeText } from "../gates/review-policy.js";
import { resolveWakeTarget } from "../store.js";

export async function persist(ctx, record) {
  const { store, now } = ctx;
  if (!store || !record.taskId) return;
  try {
    const dir = typeof store.metricsDir === "function" ? store.metricsDir(ctx.rootOf(record)) : null;
    if (!dir || typeof store.writeJsonAtomic !== "function") return;
    store.writeJsonAtomic(path.join(dir, `${record.taskId}.json`), {
      sessionID: record.sessionID,
      task_id: record.taskId,
      started_at: record.started_at,
      last_event_at: record.last_event_at,
      last_step_at: record.last_step_at,
      attached: record.attached,
      last_tool: record.last_tool,
      same_tool_run: record.same_tool_run,
      steps_without_tool: record.stepsWithoutTool,
      steps: record.steps,
      tool_calls: record.tool_calls,
      nudges: record.nudges,
      last_nudge_at: record.last_nudge_at,
      tokens: record.tokens,
      cost: record.cost,
      idle_at: record.idle_at || 0,
      stall_age_ms: record.stall_age_ms || 0,
      stall_kind: record.stall_kind || null,
      stalled: record.escalated,
    });
  } catch {
    /* metrics persistence is best-effort */
  }
}

export async function postWarn(ctx, record, kind) {
  const { store, now } = ctx;
  if (!store || typeof store.withLock !== "function" || typeof store.readBoard !== "function" || typeof store.writeBoard !== "function") {
    return;
  }
  const root = ctx.rootOf(record);
  if (!root) return;
  try {
    await store.withLock(root, async () => {
      const board = (await store.readBoard(root)) || {};
      board.messages = Array.isArray(board.messages) ? board.messages : [];
      const seq = Number(board.next_seq) || 1;
      board.messages.push({
        id: `warn-${seq}-${record.taskId || "unbound"}`,
        seq,
        from: "board",
        to: "main",
        type: "ASK",
        body: `[board] STALL:${kind} task=${record.taskId || "?"}. ${record.nudges} nudges with no progress; awaiting a human/main decision.`,
        reply_to: null,
        ts: now(),
        task_id: record.taskId || undefined,
      });
      board.next_seq = seq + 1;
      await store.writeBoard(root, board);
    });
  } catch {
    /* warn post is best-effort */
  }
}

export async function escalate(ctx, record, kind) {
  const { tasks, now } = ctx;
  if (record.escalated) return;
  record.escalated = true;
  const root = ctx.rootOf(record);
  if (record.taskId && tasks && typeof tasks.transition === "function") {
    try {
      await tasks.transition(root, record.taskId, "stalled", { stall_kind: kind, stalled_at: now() });
    } catch {
      /* the record may already be terminal */
    }
  }
  if (record.taskId && tasks && typeof tasks.addPost === "function") {
    try {
      await tasks.addPost(root, record.taskId, { type: "ASK", seq: 0, at: now() });
    } catch {
      /* counter bump is best-effort */
    }
  }
  await postWarn(ctx, record, kind);
}

export async function maybeNudge(ctx, record, kind) {
  const { cfg, wake, now } = ctx;
  const timestamp = now();
  // nudge_after_ms gates the first nudge for a lane; later nudges use the
  // per-lane interval below.
  if (
    record.nudges === 0 &&
    timestamp - (record.started_at || record.last_event_at || timestamp) < cfg.nudge_after_ms
  ) {
    return null;
  }
  if (record.nudges >= cfg.max_nudges) {
    await escalate(ctx, record, kind);
    return null;
  }
  if (record.last_nudge_at && timestamp - record.last_nudge_at < cfg.nudge_interval_ms) {
    return null; // one nudge per lane per 60s
  }
  record.nudges += 1;
  record.last_nudge_at = timestamp;
  record.last_nudge_kind = kind;

  const payload = {
    sessionID: record.sessionID,
    taskId: record.taskId,
    kind,
    header: record.taskId ? `[${record.taskId};wt-${record.taskId}]` : undefined,
    text: renderNudge(kind, {
      taskId: record.taskId,
      worktreeId: record.taskId ? `wt-${record.taskId}` : undefined,
      header: record.taskId ? `[${record.taskId};wt-${record.taskId}]` : undefined,
      tool: record.last_tool,
      steps: record.stepsWithoutTool,
      sinceSec: Math.round((timestamp - (record.lastPostAt || record.started_at || timestamp)) / 1000),
    }),
  };

  if (typeof wake === "function") {
    try {
      // Injected wake signature: wake(target, text). Prefer the stable task
      // id; the host resolves it to the lane's current session.
      const target =
        kind === "AWAIT_VERDICT" ? ctx.rootOf(record) || record.sessionID : record.taskId || record.sessionID;
      await wake(target, payload.text);
    } catch {
      /* a failed wake must not break the tick */
    }
  }
  await persist(ctx, record);
  return payload;
}

// The session bound to this root, resolved through the store bind map. A root
// that is itself a session id resolves to itself.
function rootSessionOf(store, root) {
  if (!store || !root) return null;
  let bind = {};
  try {
    bind = typeof store.readBind === "function" ? store.readBind() : {};
  } catch {
    bind = {};
  }
  try {
    return resolveWakeTarget(root, { bind }) || null;
  } catch {
    return null;
  }
}

function taskTime(task) {
  return Number(task && (task.created_at || task.updated_at || task.started_at)) || 0;
}

// Tasks in review on this root: the debt a root must drain before dispatching.
function reviewDebt(ctx, root) {
  const { tasks, store } = ctx;
  let rows = [];
  try {
    if (tasks && typeof tasks.list === "function") rows = tasks.list(root, { status: "review" });
    else if (store && typeof store.readTasks === "function") {
      const state = store.readTasks(root) || {};
      rows = (state.order || Object.keys(state.tasks || {})).map((id) => state.tasks[id]).filter(Boolean);
    }
  } catch {
    rows = [];
  }
  return rows.filter((task) => task && String(task.status) === "review");
}

function reviewDebtText(ctx, root) {
  const debt = reviewDebt(ctx, root);
  if (debt.length === 0) return null;
  const oldest = debt.reduce((a, b) => (taskTime(a) <= taskTime(b) ? a : b));
  const age = Math.max(0, Math.round((ctx.now() - taskTime(oldest)) / 60000));
  return `[board] REVIEW DEBT: ${debt.length} task(s) awaiting verdict or reviewer, oldest ${oldest.id} (${age} min). Post board_verdict or dispatch the reviewer.`;
}

// Wake the router once a successful transition leaves a task in review. The
// injected wake keeps its own 60s per-session rate limit; no second path.
// When the task's session is a finished child, also wake the root session so
// the dispatcher sees the debt instead of a lane that will never act.
export async function wakeReview(ctx, root, taskId) {
  const { tasks, wake } = ctx;
  // Review wakes are opt-in: no chat wake by default; board_* results carry
  // the debt footer instead (hooks.js). Text below stays for opt-in hosts.
  const cfg = (ctx && (ctx.cfg || ctx.config)) || {};
  if (cfg.review_wake !== true) return;
  if (typeof wake !== "function" || !taskId) return;
  try {
    const task = tasks && typeof tasks.get === "function" ? await tasks.get(root, taskId) : null;
    if (!task) return;
    const target = task.created_by || task.dispatched_by || root;
    await wake(target, reviewWakeText(task));

    const rootSession = rootSessionOf(ctx.store, root);
    const taskSession = task.session_id != null ? String(task.session_id) : null;
    if (!rootSession || !taskSession || taskSession === rootSession || String(target) === rootSession) return;
    const text = reviewDebtText(ctx, root);
    if (text) await wake(rootSession, text);
  } catch {
    /* a failed wake must not break the idle handler */
  }
}
