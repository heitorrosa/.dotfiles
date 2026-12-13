// Event normalization: raw session.* events folded into one lane record.

export function eventParts(event) {
  const props = (event && (event.properties || event.data)) || event || {};
  return {
    props,
    type: (event && (event.type || event.event || event.name)) || props.type || "",
    sessionId:
      props.sessionID ||
      props.sessionId ||
      props.session_id ||
      (event && (event.sessionID || event.sessionId)) ||
      null,
  };
}

export function ensure(ctx, sessionId, taskId) {
  const { sessions, rootFor } = ctx;
  let record = sessions.get(sessionId);
  if (!record) {
    record = {
      sessionID: sessionId,
      taskId: taskId || null,
      root: rootFor(sessionId),
      worktreeId: null,
      started_at: 0,
      last_event_at: 0,
      last_step_at: 0,
      busy: false,
      attached: false,
      last_tool: null,
      same_tool_run: 0,
      tool_calls: 0,
      steps: 0,
      stepsWithoutTool: 0,
      tool_in_step: false,
      unread: 0,
      asks: 0,
      nudges: 0,
      last_nudge_at: 0,
      last_nudge_kind: null,
      escalated: false,
      ended: false,
      ended_at: 0,
      result_seen: false,
      last_board_at: 0,
      fired: Object.create(null),
      tokens: {},
      cost: 0,
      taskStatus: "unknown",
      lastPostAt: 0,
    };
    sessions.set(sessionId, record);
  }
  if (taskId && !record.taskId) record.taskId = taskId;
  if (!record.root) record.root = rootFor(sessionId);
  return record;
}

/**
 * Seed a lane record from the task record on attach/bind, so the context
 * hook renders a board block before any session event arrives.
 */
export function seed(ctx, sessionId, patch = {}) {
  if (!sessionId) return null;
  const record = ensure(ctx, sessionId, patch.taskId);
  if (patch.taskId) record.taskId = String(patch.taskId);
  if (patch.root) record.root = String(patch.root);
  if (patch.worktreeId) record.worktreeId = String(patch.worktreeId);
  if (patch.attached != null) record.attached = Boolean(patch.attached);
  if (patch.status) record.taskStatus = String(patch.status);
  if (patch.lastPostAt != null) record.lastPostAt = Number(patch.lastPostAt) || 0;
  // Seed the quiet clock: an unseeded 0 would make idle_at - 0 always look
  // like decades of silence, so a fresh lane would wake REVIEW READY on its
  // first idle. A seeded lane is quiet for 0ms, not since the epoch.
  if (!record.started_at) record.started_at = patch.started_at ?? ctx.now();
  if (!record.last_event_at) record.last_event_at = ctx.now();
  return record;
}

export function touch(record, timestamp) {
  record.last_event_at = timestamp;
  // A new event is a fresh epoch: stalled flags may fire again.
  record.fired = Object.create(null);
}

export function ingest(ctx, event) {
  if (ctx.state.stopped || !event) return;
  const { props, type, sessionId } = eventParts(event);
  if (!sessionId) return;
  const taskId = props.taskID || props.task_id || props.taskId || null;
  const record = ensure(ctx, sessionId, taskId);
  const timestamp = ctx.now();
  touch(record, timestamp);

  switch (type) {
    case "session.execution.started":
      record.busy = true;
      record.ended = false;
      record.ended_at = 0;
      record.result_seen = false;
      record.started_at = record.started_at || timestamp;
      record.stepsWithoutTool = 0;
      break;
    case "session.execution.succeeded":
    case "session.execution.failed":
    case "session.execution.interrupted":
      // The host reports the worker session ended here even when no
      // session.idle follows (foreground subagents). Keep the stamp so tick can
      // settle a running task that never posted a RESULT.
      record.busy = false;
      record.outcome = type;
      record.ended = true;
      record.ended_at = timestamp;
      break;
    case "session.step.started":
      record.busy = true;
      record.steps += 1;
      record.last_step_at = timestamp;
      record.tool_in_step = false;
      break;
    case "session.step.ended":
    case "session.step.failed":
      record.last_step_at = timestamp;
      if (!record.tool_in_step) record.stepsWithoutTool += 1;
      record.tool_in_step = false;
      break;
    case "session.tool.called": {
      const tool = props.tool || props.name || props.toolName || props.tool_name || "unknown";
      if (record.last_tool === tool) record.same_tool_run += 1;
      else {
        record.last_tool = tool;
        record.same_tool_run = 1;
      }
      record.tool_calls += 1;
      record.tool_in_step = true;
      record.stepsWithoutTool = 0;
      // Heartbeat source: any board tool call proves the task-bound worker is
      // alive, so tick can stamp the task's last-seen time.
      if (typeof tool === "string" && tool.startsWith("board_")) record.last_board_at = timestamp;
      break;
    }
    case "session.tool.success":
      record.same_tool_run = 0;
      break;
    case "session.tool.failed":
      record.same_tool_run += 1;
      break;
    case "session.inbox.delivered": {
      record.unread += 1;
      const messageType = String(
        props.messageType || props.kind || props.message_type || props.type || "",
      ).toUpperCase();
      if (messageType === "ASK") record.asks += 1;
      break;
    }
    case "session.idle":
      record.busy = false;
      record.idle_at = timestamp;
      break;
    case "session.status":
      // The host reports a finished turn as a status event, not session.idle.
      if ((props.status && props.status.type) === "idle" || (props.status && props.status.idle === true)) {
        record.busy = false;
        record.idle_at = timestamp;
      }
      break;
    case "session.usage.updated":
      if (props.tokens && typeof props.tokens === "object") {
        record.tokens = { ...record.tokens, ...props.tokens };
      }
      if (props.cost != null) record.cost = Number(props.cost) || 0;
      break;
    case "worktree.updated":
      if (props.attached != null) record.attached = Boolean(props.attached);
      if (props.path) record.worktree_path = props.path;
      break;
    case "board.task.attached":
    case "session.task.bound":
      record.attached = true;
      if (props.taskID || props.task_id) record.taskId = props.taskID || props.task_id;
      break;
    default:
      break;
  }

  if (props.attached === true) record.attached = true;
  if (props.header && typeof props.header === "string") {
    const match = /^\[([A-Za-z0-9_-]+);([A-Za-z0-9_-]+)\]/.exec(props.header.trim());
    if (match && !record.taskId) record.taskId = match[1];
  }
}

export async function resolveTask(ctx, record) {
  const { tasks, rootOf } = ctx;
  if (!tasks) return null;
  const root = rootOf(record);
  if (!root) return null;
  try {
    if (record.taskId && typeof tasks.get === "function") {
      const task = await tasks.get(root, record.taskId);
      if (task) return task;
    }
    if (!record.taskId && typeof tasks.list === "function") {
      const list = (await tasks.list(root, {})) || [];
      const found = list.find((task) => task.session_id === record.sessionID);
      if (found) {
        record.taskId = found.id;
        return found;
      }
    }
  } catch {
    return null;
  }
  return null;
}
