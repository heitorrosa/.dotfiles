// Response formatting and metric rendering helpers.
import { worktreeIdOf } from "../tasks/rules.js";
import { headerFor } from "./context.js";

export function errJson(message) {
  return JSON.stringify({ error: "Conflict", message }, null, 2);
}

export function okJson(value) {
  return JSON.stringify(value, null, 2);
}

export function renderTable(rows, columns) {
  if (!Array.isArray(rows) || rows.length === 0) return "(none)";
  const cols = columns || Object.keys(rows[0] || {});
  const cell = (v) => (v == null ? "" : String(v));
  const widths = cols.map((c) => Math.max(c.length, ...rows.map((r) => cell(r[c]).length)));
  const line = (vals) => vals.map((v, i) => cell(v).padEnd(widths[i])).join("  ");
  return [line(cols), line(widths.map((w) => "-".repeat(w))), ...rows.map((r) => line(cols.map((c) => r[c])))].join("\n");
}

export function metricsApi(deps) {
  return deps.metrics || {};
}

export function countBy(list, key) {
  const out = {};
  for (const item of list || []) {
    const k = item && item[key] != null ? item[key] : "unknown";
    out[k] = (out[k] || 0) + 1;
  }
  return out;
}

export function fallbackBoardMetrics(list, config) {
  const byStatus = countBy(list, "status");
  const running = (byStatus.dispatching || 0) + (byStatus.running || 0);
  return {
    counts: byStatus,
    queue: byStatus.queued || 0,
    ready: byStatus.ready || 0,
    running,
    stalled: byStatus.stalled || 0,
    free_slots: null,
  };
}

export function taskPayload(task) {
  if (!task) return { ok: false };
  const wt = task.worktree;
  return {
    ok: true,
    task_id: task.id,
    status: task.status,
    header: task.header || headerFor(task.id, wt && wt.id),
    worktree_id: worktreeIdOf(task),
    worktree: wt ? wt.path || null : null,
    workspace: task.workspace || "git",
    worktree_key: task.worktree_key ?? null,
    role: task.role ?? null,
    brief: task.brief || null,
    session_id: task.session_id || null,
    attempts: task.attempts || 0,
    dispatched_by: task.dispatched_by == null ? null : String(task.dispatched_by),
    parent_task_id: task.parent_task_id == null ? null : String(task.parent_task_id),
    review_mode: task.review_mode || "none",
    review_state: task.review_state || "none",
    reviewer_session_id: task.reviewer_session_id == null ? null : String(task.reviewer_session_id),
    reviewer_session_ids: Array.isArray(task.reviewer_session_ids) ? [...task.reviewer_session_ids] : [],
    review_round: Number.isFinite(Number(task.review_round)) ? Number(task.review_round) : 0,
    review_requested_at: task.review_requested_at ?? null,
    review_started_at: task.review_started_at ?? null,
    review_deadline_at: task.review_deadline_at ?? null,
  };
}

export function renderTaskTable(rows, deps) {  const fmt = metricsApi(deps).formatTable;
  if (typeof fmt === "function") {
    try {
      return fmt(
        rows.map((r) => ({ ...r, deps: (r.deps || []).join(","), worktree: r.worktree || "-" })),
        ["id", "status", "agent", "attempts", "deps", "title"],
      );
    } catch {
      /* fall through */
    }
  }
  return renderTable(
    rows.map((r) => ({
      id: r.id,
      status: r.status,
      agent: r.agent,
      attempts: r.attempts,
      deps: (r.deps || []).join(","),
      title: r.title,
    })),
    ["id", "status", "agent", "attempts", "deps", "title"],
  );
}
