// Bound-role permission matrix for the board tool surface.
// One module owns the table: a role may call only the tools its allowlist
// names, and a board tool missing from the list is denied. Pure Node: no
// store, ctx, or host imports, so it is unit-testable and importable anywhere.

export const ROLES = ["conductor", "reviewer", "worker", "unbound"];

// Read-only discovery: safe for every role, including an unbound session.
const READ_TOOLS = ["board_read", "board_digest", "board_task_list", "board_task_metrics"];

// Every board tool registerTools() registers. Kept explicit so a new tool is
// denied for every role until it is added here (fail closed by default).
export const BOARD_TOOLS = [
  "board_attach",
  "board_post",
  "board_read",
  "board_reset",
  "board_task_create",
  "board_task_claim",
  "board_task_attach",
  "board_task_list",
  "board_task_metrics",
  "board_task_resume",
  "board_task_cancel",
  "board_worktree_remove",
  "board_merge",
  "board_verdict",
  "board_digest",
];

export const ROLE_TOOLS = {
  // The board root / main ("prime") session: the whole surface.
  conductor: [...BOARD_TOOLS],
  // A review seat: reads and verdicts the task under review. board_verdict
  // checks that the caller really holds the seat for that task. No board_post
  // (the worker channel), no task lifecycle, no board_task_attach (role
  // switching), no worktree removal, no merge.
  reviewer: [...READ_TOOLS, "board_verdict"],
  // A task's own session: read, report, and (re)attach itself. No verdict,
  // no task lifecycle, no worktree removal.
  worker: [...READ_TOOLS, "board_post", "board_task_attach"],
  // No task identity, and every unknown role value: reads plus the two
  // identity bootstraps, whose headers the tools still validate.
  unbound: [...READ_TOOLS, "board_attach", "board_task_attach"],
};

// Namespaced tool names (mcp__board__board_post, board.board_post) resolve to
// the same last segment as the bare tool.
export function toolName(tool) {
  return String(tool == null ? "" : tool)
    .split(/\.|__/)
    .pop();
}

// Role aliases: "prime" is the harness name for the conductor.
export function normalizeRoleName(value) {
  const raw = String(value == null ? "" : value)
    .trim()
    .toLowerCase();
  if (!raw) return null;
  if (raw === "prime" || raw === "main" || raw === "conductor") return "conductor";
  if (raw === "reviewer") return "reviewer";
  if (raw === "worker") return "worker";
  if (raw === "unbound" || raw === "unknown" || raw === "none") return "unbound";
  return null;
}

// The allowlist for a role. Unknown role values get the unbound list: read
// only, never a mutation.
export function allowedTools(role) {
  const name = normalizeRoleName(role);
  return (name && ROLE_TOOLS[name]) || ROLE_TOOLS.unbound;
}

// True only when the role's allowlist names the tool. Non-board tools are not
// governed here: worktree, shell and file permissions are the host's job.
export function can(role, tool) {
  const name = toolName(tool);
  if (!name.startsWith("board_")) return true;
  return allowedTools(role).includes(name);
}

// Matrix decision with a model-readable refusal.
export function check(role, tool) {
  const roleName = normalizeRoleName(role) || "unbound";
  const name = toolName(tool);
  if (can(roleName, name)) return { ok: true, role: roleName, tool: name };
  return {
    ok: false,
    role: roleName,
    tool: name,
    error:
      `[board] ROLE DENIED: the '${roleName}' role may not call ${name}. ` +
      `Allowed: ${allowedTools(roleName).join(", ")}.`,
  };
}

// The role a bound identity grants. Task metadata (`task.role`) is never
// consulted: only the session's actual binding can grant a role, so a task
// field can never escalate a session.
export function identityRole(identity) {
  if (!identity) return null;
  if (identity.role === "reviewer") return "reviewer";
  if (identity.role === "worker") return "worker";
  return identity.task ? "worker" : null;
}

/**
 * Resolve the caller's bound role. Order matters:
 *   1. a task-bound session (worker or review seat) is never the conductor;
 *   2. the root session itself is the conductor;
 *   3. a top-level "main" session bound to the root is the conductor;
 *   4. everything else is unbound: reads plus bootstraps only.
 */
export async function resolveRole({ sessionID, root, identity = null, store = null, ctx = null } = {}) {
  const bound = identityRole(identity);
  if (bound) return bound;
  const sid = String(sessionID || "");
  if (!sid) return "unbound";
  if (root && sid === String(root)) return "conductor";
  if (root && store && typeof store.isCallerMain === "function") {
    const getSession = async (id) => {
      const api = ctx && ctx.session;
      if (!api || typeof api.get !== "function") return null;
      return api.get({ sessionID: id });
    };
    try {
      if (await store.isCallerMain(String(root), sid, getSession)) return "conductor";
    } catch {
      /* fall through to unbound */
    }
  }
  return "unbound";
}

// Hook-facing gate: board tools only, resolved against the live bindings.
export function createRoleGate({ store = null, ctx = null, log = null } = {}) {
  async function beforeTool(event, { root = null, identity = null } = {}) {
    if (!event || typeof event.tool !== "string") return undefined;
    if (!toolName(event.tool).startsWith("board_")) return undefined;
    const sessionID = String(event.sessionID || "");
    const role = await resolveRole({ sessionID, root, identity, store, ctx });
    const verdict = check(role, event.tool);
    if (verdict.ok) return undefined;
    if (typeof log === "function") log("role gate blocked", verdict.tool, "session", sessionID, "role", role);
    return { block: true, content: verdict.error, role, tool: verdict.tool };
  }
  return { beforeTool, resolveRole };
}
