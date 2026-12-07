// Review policy: one place that decides the review-mode defaults and the
// board line a wake carries. Pure functions, no I/O, no plugin imports.

export const REVIEW_NOTE_RE = /\[board\]\s*REVIEW (?:READY|REQUIRED|DEBT)?[^\n]*/i;

/**
 * Normalize the review fields of a task patch. Legacy `kind`/`review_of` are
 * still accepted for old callers; new rows ignore them and use `review_mode`.
 */
export function normalizeReview(patch = {}, parentTask = null) {
  const p = patch && typeof patch === "object" ? patch : {};
  const kind = p.kind === "review" || p.review_of ? "review" : "task";
  const parent_task_id = p.parent_task_id ? String(p.parent_task_id) : null;
  const review_of = p.review_of
    ? String(p.review_of)
    : kind === "review" && (parent_task_id || (parentTask && parentTask.id))
      ? String(parent_task_id || parentTask.id)
      : null;
  const review_mode =
    p.review_mode === "self" || p.review_mode === "subagent"
      ? p.review_mode
      : kind === "review"
        ? "self"
        : "subagent";
  return { kind, review_of, parent_task_id, review_mode };
}

/** Review states that still hold the worker until a verdict lands. */
const PENDING_STATES = new Set(["requested", "active"]);

function asList(value) {
  if (value == null) return [];
  if (value instanceof Map) return [...value.values()];
  if (value instanceof Set || Array.isArray(value)) return [...value];
  if (typeof value === "object") return Object.values(value);
  return [value];
}

/**
 * Review debt derived from task state (never from wake text or memory maps).
 *
 * A row is pending debt when it is status `review` and review_state is
 * `requested` or `active`. `own` is the subset whose `session_id` is the
 * caller: those are the reviews that block the caller's own mutating tools.
 * `total` is the board-wide pending count the footer reports.
 */
export function pendingReviewsFor(tasks, sessionId) {
  const all = asList(tasks).filter((t) => t && typeof t === "object");
  const sid = sessionId == null || sessionId === "" ? null : String(sessionId);
  const debt = all.filter(
    (t) => String(t.status) === "review" && PENDING_STATES.has(String(t.review_state)),
  );
  const own = sid
    ? debt
        .filter((t) => t.session_id != null && String(t.session_id) === sid)
        .map((t) => String(t.id))
    : [];
  return { own, total: debt.length };
}

/** The board line a wake carries for this task. */
export function reviewWakeText(task) {
  const t = task && typeof task === "object" ? task : {};
  const id = t.id || "?";
  if (t.kind === "review") {
    return `[board] REVIEWER DONE ${id} for ${t.review_of || "?"}. Post a verdict.`;
  }
  if (t.review_mode === "self") {
    return `[board] REVIEW READY ${id} mode=self. Inspect and post a verdict.`;
  }
  return `[board] REVIEW READY ${id} mode=subagent. Create a reviewer task with parent_task_id=${id}.`;
}
