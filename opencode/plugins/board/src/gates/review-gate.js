// Review gate: a session with an unresolved review may only do read-only
// work plus the board calls that resolve the review.
// No @opencode/plugin import. No ctx access.

import { REVIEW_NOTE_RE } from "./review-policy.js";

const READ_TOOLS = new Set([
  "read", "execute",
  "grep",
  "glob",
  "list",
  "board_read",
  "board_digest",
  "board_verdict",
  "board_task_create",
  "board_task_cancel",
  "board_task_resume",
  "board_task_attach",
  "board_attach",
  "board_post",
  "session_read",
  "session_metrics",
  "session_list",
]);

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
  const state = new Map();

  function pending(sessionID) {
    const set = state.get(sessionID);
    return set ? [...set] : [];
  }

  function note(sessionID, text) {
    const sid = String(sessionID || "");
    if (!sid) return;
    const match = REVIEW_NOTE_RE.exec(String(text || ""));
    if (!match) return;
    let set = state.get(sid);
    if (!set) state.set(sid, (set = new Set()));
    set.add(match[1]);
  }

  function clear(sessionID, taskID) {
    const set = state.get(sessionID);
    if (!set || taskID == null) return;
    set.delete(String(taskID));
    if (set.size === 0) state.delete(sessionID);
  }

  function beforeTool(event, task) {
    if (!event) return undefined;
    const sid = String(event.sessionID || "");
    const ids = pending(sid);
    if (ids.length === 0) return undefined;

    const tool = String(event.tool || "");
    if (READ_TOOLS.has(tool)) return undefined;

    // A terminal task cannot be reviewed anymore: drop it and stop blocking.
    if (task && TERMINAL.has(String(task.status || ""))) {
      if (task.id != null) clear(sid, task.id);
      if (pending(sid).length === 0) return undefined;
    }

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
    const tool = String(event.tool || "");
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

