// Flag and snapshot computation over the shared lane records.

export const ACTIVE = new Set(["dispatching", "running"]);

export function flagsFor(ctx, record, task, timestamp) {
  const { cfg } = ctx;
  // Only lanes with a task are stall-flag eligible; the main session has no taskId.
  if (!record.taskId) return [];
  const flags = [];
  const status = (task && task.status) || record.taskStatus || "unknown";
  if (record.busy && record.last_event_at && timestamp - record.last_event_at > cfg.stall_idle_ms) {
    flags.push("IDLE");
  }
  if (record.same_tool_run >= cfg.loop_threshold) flags.push("LOOP");
  else if (record.stepsWithoutTool >= cfg.no_progress_steps) flags.push("NO_PROGRESS");
  const lastPost = record.lastPostAt || (task && (task.last_post_at || task.started_at || task.created_at)) || 0;
  const age = lastPost ? timestamp - lastPost : 0;
  if (ACTIVE.has(status) && lastPost && age > cfg.stall_board_ms) {
    // The session lifecycle picks the flag. An ended or still-busy session can
    // no longer post a STATUS, so silence is UNREPORTED; an idle-but-open one
    // can still act, so silence there is NO_PROGRESS. The age rides along for
    // the nudge text and the stall patch.
    const gone = record.ended === true || record.busy === true || record.result_seen === true;
    flags.push(gone ? "UNREPORTED" : "NO_PROGRESS");
    record.stall_age_ms = age;
  }
  if (status === "review" && lastPost && timestamp - lastPost > cfg.await_verdict_ms) flags.push("AWAIT_VERDICT");
  if (
    ACTIVE.has(status) &&
    !record.attached &&
    record.started_at &&
    timestamp - record.started_at > cfg.unattached_ms
  ) {
    flags.push("UNATTACHED");
  }
  return [...new Set(flags)];
}

export function snapshot(ctx, sessionId) {
  const record = ctx.sessions.get(sessionId);
  if (!record) return null;
  return {
    sessionID: record.sessionID,
    taskId: record.taskId || null,
    status: record.taskStatus || "unknown",
    attached: Boolean(record.attached),
    worktreeId: record.worktreeId || null,
    root: ctx.rootOf(record),
    lastPostAt: record.lastPostAt || 0,
    unread: record.unread || 0,
    asks: record.asks || 0,
    nudges: record.nudges || 0,
    lastNudgeAt: record.last_nudge_at || 0,
    startedAt: record.started_at || 0,
    lastEventAt: record.last_event_at || 0,
    idleAt: record.idle_at || 0,
  };
}

export function isLive(ctx, root) {
  if (!root) return false;
  for (const record of ctx.sessions.values()) {
    if (ctx.rootOf(record) === root) return true;
  }
  return false;
}
