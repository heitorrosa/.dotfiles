// Deterministic STATUS cadence gate. The counter resets on a real board post
// (a change in task.last_post_at from any session on the task) or a successful
// board_post/board_verdict call, never because a nudge footer was appended.
// No @opencode/plugin import. No ctx.

export const STATUS_NUDGE_TEXT = "\n\nSTATUS due: post STATUS now (done, next, blocker).";

// Namespaced tool names (mcp__board__board_post, board.board_post) must
// resolve to the same last segment as the bare tool.
function lastSegment(tool) {
  return String(tool || "").split(/\.|__/).pop();
}

// Tools refused while blocked. Anything else (including board_post and every
// read-only tool) stays allowed; the set is an allow-by-default deny list.
const MUTATING = new Set(["edit", "write", "patch", "shell", "subagent", "task"]);

// A successful post or verdict ends the cadence window outright.
const RESET_TOOLS = new Set(["board_post", "board_verdict"]);

// Read-only discovery is allowed and does not advance the call count.
const NO_COUNT = new Set(["read", "grep", "glob", "list", "read_shell"]);

// A task in one of these states never blocks its session.
const NOT_BLOCKING = new Set(["review", "done", "cancelled", "failed", "stalled"]);

export function createStatusGate({ config = {}, log } = {}) {
  const state = new Map();
  const cfg = {
    everyCalls: Number(config.cadence_every_calls) || 0,
    everyMs: Number(config.cadence_every_ms) || 0,
    blockCalls: Number(config.cadence_block_calls) || 0,
    blockMs: Number(config.cadence_block_ms) || 0,
    repeatMs: Number(config.cadence_repeat_ms) || 0,
  };

  function baseline(task, now) {
    return Number(task && (task.last_post_at || task.started_at || task.created_at)) || now;
  }

  // Returns the live entry, resetting it when last_post_at moved forward.
  function entryFor(sessionID, task, now) {
    const postAt = Number(task && task.last_post_at) || 0;
    let e = state.get(sessionID);
    if (!e) {
      e = {
        calls: 0,
        lastPostAt: baseline(task, now),
        lastNudgeAt: 0,
        blocked: false,
        nudgeCalls: 0,
        seenPostAt: postAt,
      };
      state.set(sessionID, e);
      return e;
    }
    if (postAt > e.seenPostAt) {
      // A real board post on this task: reset the clock and lift the block.
      e.calls = 0;
      e.lastPostAt = postAt;
      e.lastNudgeAt = 0;
      e.nudgeCalls = 0;
      e.blocked = false;
      e.seenPostAt = postAt;
    } else if (postAt > 0) {
      e.seenPostAt = postAt;
    }
    return e;
  }

  function overdue(e, now) {
    const elapsed = now - e.lastPostAt;
    return (
      (cfg.everyCalls > 0 && e.calls >= cfg.everyCalls) ||
      (cfg.everyMs > 0 && elapsed >= cfg.everyMs)
    );
  }

  function blockDue(e, now) {
    const elapsed = now - e.lastPostAt;
    return (
      e.blocked ||
      (cfg.blockCalls > 0 && e.calls >= cfg.blockCalls) ||
      (cfg.blockMs > 0 && elapsed >= cfg.blockMs)
    );
  }

  // before: refuse a mutating tool while the session's task is blocked.
  function beforeTool(event, task) {
    if (!event || !task) return undefined;
    const sessionID = String(event.sessionID || "");
    if (!sessionID) return undefined;
    if (NOT_BLOCKING.has(String(task.status || ""))) return undefined;
    const tool = lastSegment(event.tool);
    if (!MUTATING.has(tool)) return undefined;

    const now = Date.now();
    const e = entryFor(sessionID, task, now);
    if (!blockDue(e, now)) return undefined;
    e.blocked = true;
    if (typeof log === "function") log("status gate blocked", tool, "session", sessionID, "task", task.id);
    return {
      block: true,
      content: `[board] STATUS REQUIRED: ${task.id}. Post STATUS via board_post, then continue.`,
    };
  }

  // after: count the call, reset on a real post, and report whether to nudge.
  function afterTool(event, task) {
    if (!event || typeof event.tool !== "string" || !task) return false;
    const sessionID = String(event.sessionID || "");
    if (!sessionID) return false;

    const now = Date.now();
    const e = entryFor(sessionID, task, now);
    const tool = lastSegment(event.tool);
    if (RESET_TOOLS.has(tool)) {
      e.calls = 0;
      e.lastPostAt = now;
      e.lastNudgeAt = 0;
      e.nudgeCalls = 0;
      e.blocked = false;
    }
    const counted = !tool.startsWith("board_") && tool !== "subagent" && !NO_COUNT.has(tool);
    if (counted) e.calls += 1;

    if (!overdue(e, now)) {
      if (blockDue(e, now) && !NOT_BLOCKING.has(String(task.status || ""))) e.blocked = true;
      return false;
    }

    // Repeat at most once per cadence_repeat_ms AND 4 additional counted calls.
    const canRepeat =
      e.lastNudgeAt === 0 ||
      ((cfg.repeatMs <= 0 || now - e.lastNudgeAt >= cfg.repeatMs) &&
        e.calls - e.nudgeCalls >= 4);
    if (!canRepeat) return false;

    e.lastNudgeAt = now;
    e.nudgeCalls = e.calls;
    return true;
  }

  function clear(sessionID) {
    if (sessionID == null) return;
    state.delete(String(sessionID));
  }

  function dispose() {
    state.clear();
  }

  return { beforeTool, afterTool, clear, dispose, _state: state };
}
