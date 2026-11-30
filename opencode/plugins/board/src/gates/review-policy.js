// Review policy: one place that decides whether a task is work or a review,
// who reviews it, and the board line that wakes the next actor. Pure functions,
// no I/O, no plugin imports.

// Matches a review wake line and captures the task id. Shared by the wake and
// the review gate so the two cannot drift.
export const REVIEW_NOTE_RE = /\[board\] (?:REVIEW READY|REVIEWER DONE) ([A-Za-z0-9_-]+)/;

/**
 * Normalize the review fields of a task patch.
 * - kind "review" when patch.kind is "review" or a review_of is given.
 * - review_of defaults to the parent task for review tasks.
 * - review_mode defaults to "self" for reviews, "subagent" for normal tasks.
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
