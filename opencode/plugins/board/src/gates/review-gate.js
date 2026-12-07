// Review gate: derive review debt from task state and refuse the tools that do
// not resolve it. No @opencode/plugin import. No ctx access.
//
// Two actors are policed here:
//  - a worker whose own task is parked in review (review_state requested|active)
//    may still read and post, but not mutate the tree;
//  - a reviewer seat may read, execute, post and verdict, but not mutate.

import { pendingReviewsFor } from "./review-policy.js";

const READ_TOOLS = new Set([
  "read", "execute",
  "grep",
  "glob",
  "list",
  "read_shell",
  "session_read",
  "session_metrics",
  "session_list",
]);

// A worker with unresolved review debt may not change the tree or dispatch.
const MUTATING = new Set([
  "edit",
  "write",
  "patch",
  "shell",
  "subagent",
  "task",
  "board_task_create",
  "board_task_resume",
  "board_task_cancel",
]);

// A reviewer seat is read-scoped: no tree edits, no dispatch, no task mutation.
const REVIEWER_DENIED = new Set([
  "edit",
  "write",
  "patch",
  "shell",
  "subagent",
  "task",
  "board_task_create",
  "board_task_resume",
  "board_task_cancel",
]);

// Namespaced tool names (channels.channel_post, mcp__channels__channel_post)
// must resolve to the same last segment as the bare tool.
function lastSegment(tool) {
  return String(tool || "").split(/\.|__/).pop();
}

// beforeTool's second argument is the caller's task ({id,...}) or a context
// object ({task, role, tasks}). Accept both so hooks can hand over whatever it
// has without a second constructor surface.
function contextOf(data) {
  if (!data || typeof data !== "object") return { task: null, role: null, tasks: null };
  if (data.task !== undefined || data.role !== undefined || data.tasks !== undefined) {
    return {
      task: data.task && typeof data.task === "object" ? data.task : null,
      role: data.role != null ? String(data.role) : null,
      tasks: Array.isArray(data.tasks) ? data.tasks : null,
    };
  }
  return { task: data.id != null ? data : null, role: null, tasks: null };
}

export function createReviewGate({ log } = {}) {
  function beforeTool(event, data) {
    if (!event) return undefined;
    const sid = String(event.sessionID || "");
    if (!sid) return undefined;
    const { task, role, tasks } = contextOf(data);
    const tool = lastSegment(event.tool);

    // Reviewer seat: allow the read/verdict surface, refuse mutation.
    if (role === "reviewer") {
      if (REVIEWER_DENIED.has(tool)) {
        if (typeof log === "function") log("review gate blocked reviewer", tool, "session", sid);
        return {
          block: true,
          content: `[board] REVIEWER SEAT: ${tool} is not allowed. Read, execute, board_read, board_post, board_verdict only.`,
        };
      }
      return undefined;
    }

    // Worker debt: tasks in review whose session_id is this caller.
    const pool = tasks || (task ? [task] : []);
    const { own } = pendingReviewsFor(pool, sid);
    if (own.length === 0) return undefined;
    if (!MUTATING.has(tool)) return undefined;

    if (typeof log === "function") log("review gate blocked", tool, "session", sid, "pending", own.join(","));
    return {
      block: true,
      content: `[board] REVIEW REQUIRED: ${own.join(", ")}. Post board_verdict, wait for the reviewer, cancel, or resume.`,
    };
  }

  // Kept for the hook pipeline. Debt is state-derived, so a successful
  // verdict/cancel/resume has already changed the task; nothing to clear here.
  function afterTool() {}

  // No memory map remains; retained so legacy callers do not throw.
  function pending() {
    return [];
  }

  return { beforeTool, afterTool, pending };
}
