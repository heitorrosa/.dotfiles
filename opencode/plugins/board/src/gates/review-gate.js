// Review gate: a session with an unresolved review may only do read-only
// work plus the board calls that resolve the review.
// No @opencode/plugin import. No ctx access.

import { REVIEW_NOTE_RE, pendingReviewsFor } from "./review-policy.js";

const READ_TOOLS = new Set([
  "read", "execute",
  "grep",
  "glob",
  "list",
  "session_read",
  "session_metrics",
  "session_list",
]);

// Namespaced tool names (channels.channel_post, mcp__channels__channel_post)
// must resolve to the same last segment as the bare tool.
function lastSegment(tool) {
  return String(tool || "").split(/\.|__/).pop();
}

function isChannelTool(tool) {
  return lastSegment(tool).startsWith("channel_");
}

function isBoardTool(tool) {
  return lastSegment(tool).startsWith("board_");
}

const REVIEWER_DONE_RE = /\[board\] REVIEWER DONE [A-Za-z0-9_-]+ for ([A-Za-z0-9_-]+)/;

// A tool result is the board's JSON string ({ok:true,...} or {error,message}),
// a plain string, or a host part array. Only a successful call resolves debt,
// so a refusal/error/ok:false must leave the review pending.
function resultSignalsFailure(result) {
  const seen = new Set();
  const visit = (value, depth) => {
    if (value == null || depth > 6) return false;
    if (typeof value === "string") {
      const text = value.trim();
      if ((text.startsWith("{") && text.endsWith("}")) || (text.startsWith("[") && text.endsWith("]"))) {
        try {
          return visit(JSON.parse(text), depth + 1);
        } catch {
          /* not JSON; fall through to text markers */
        }
      }
      return (
        /["']?\bok["']?\s*[:=]\s*false\b/i.test(text) ||
        /["']?\bsuccess["']?\s*[:=]\s*false\b/i.test(text) ||
        /["']?\berror["']?\s*[:=]/.test(text) ||
        /\brefus(?:ed|al)\b/i.test(text)
      );
    }
    if (Array.isArray(value)) return value.some((item) => visit(item, depth + 1));
    if (typeof value === "object") {
      if (seen.has(value)) return false;
      seen.add(value);
      if (value.ok === false || value.success === false) return true;
      if (value.refused === true || value.refusal === true) return true;
      if (value.error != null && value.error !== false && value.error !== "") return true;
      for (const key of ["content", "text", "value", "result", "output", "data", "parts", "message"]) {
        if (value[key] != null && visit(value[key], depth + 1)) return true;
      }
      return false;
    }
    return false;
  };
  return visit(result, 0);
}

function failed(event) {
  if (!event) return false;
  if (event.status === "failed" || event.status === "error" || event.error) return true;
  return resultSignalsFailure(event.result);
}

// Terminal task states never hold a session for review; a pending id that
// reached one of these is stale and must not block.
const TERMINAL = new Set(["done", "cancelled", "failed"]);

// The host may wrap tool arguments in {input}/{args}/{arguments}, sometimes nested.
function argValue(event, key) {
  const roots = [event?.input, event?.args, event?.arguments];
  const seen = new Set();
  for (const root of roots) {
    if (!root || typeof root !== "object" || seen.has(root)) continue;
    seen.add(root);
    if (root[key] != null) return root[key];
    for (const nested of [root.args, root.input, root.arguments]) {
      if (nested && typeof nested === "object" && nested[key] != null) return nested[key];
    }
  }
  return undefined;
}

export function createReviewGate({ log } = {}) {
  // Map<sessionID, Map<taskID, record>>; record keeps review_of/parent_task_id
  // so debt can be classified as the session's own or a child's.
  const state = new Map();

  function records(sessionID) {
    return state.get(sessionID) || new Map();
  }

  function pending(sessionID) {
    return [...records(sessionID).keys()];
  }

  function note(sessionID, text) {
    const sid = String(sessionID || "");
    if (!sid) return;
    const body = String(text || "");
    const match = REVIEW_NOTE_RE.exec(body);
    if (!match) return;
    const id = match[1];
    const done = REVIEWER_DONE_RE.exec(body);
    let map = state.get(sid);
    if (!map) state.set(sid, (map = new Map()));
    const prev = map.get(id) || {};
    map.set(id, { ...prev, id, review_of: done ? done[1] : prev.review_of ?? null });
  }

  function clear(sessionID, taskID) {
    const map = state.get(sessionID);
    if (!map || taskID == null) return;
    map.delete(String(taskID));
    if (map.size === 0) state.delete(sessionID);
  }

  function beforeTool(event, task) {
    if (!event) return undefined;
    const sid = String(event.sessionID || "");
    const all = records(sid);
    if (all.size === 0) return undefined;

    // A terminal task cannot be reviewed anymore: drop it and stop blocking.
    if (task && task.id != null && TERMINAL.has(String(task.status || ""))) {
      clear(sid, task.id);
      if (records(sid).size === 0) return undefined;
    }

    const tool = String(event.tool || "");
    if (READ_TOOLS.has(tool) || isChannelTool(tool) || isBoardTool(tool)) return undefined;

    // The session's tasks: the one it is attached to plus any REVIEW READY ids
    // (those are work items, not reviews, so they carry no review_of).
    const owned = [...records(sid).values()].filter((r) => !r.review_of).map((r) => r.id);
    if (task && task.id != null) owned.push(String(task.id));
    const { own, child } = pendingReviewsFor(records(sid), owned);

    // Child review debt may still dispatch work; own debt may not.
    if (lastSegment(tool) === "subagent" && own.length === 0 && child.length > 0) return undefined;

    const ids = pending(sid);
    if (typeof log === "function") log("review gate blocked", tool, "session", sid, "pending", ids.join(","));
    return {
      block: true,
      content: `[board] REVIEW REQUIRED: ${ids.join(", ")}. Post board_verdict, create a reviewer task with parent_task_id, cancel, or resume.`,
    };
  }

  function afterTool(event) {
    if (!event || event.status !== "completed") return;
    const sid = String(event.sessionID || "");
    if (!sid || !state.has(sid)) return;
    // An error, refusal, or ok:false result is not a resolution: keep the debt.
    if (failed(event)) return;
    // Namespaced tools (mcp__board__board_verdict, board.board_verdict) must
    // resolve to the same bare tool name as the direct call.
    const tool = lastSegment(event.tool);
    const key =
      tool === "board_task_create"
        ? argValue(event, "parent_task_id")
        : tool === "board_verdict" || tool === "board_task_cancel" || tool === "board_task_resume"
          ? argValue(event, "task_id")
          : null;
    if (key != null) clear(sid, key);
  }

  return { note, beforeTool, afterTool, pending };
}

