// Task tools: create, claim, attach, list, resume, cancel, verdict.
import fs from "node:fs";
import path from "node:path";
import { parseHeader } from "../ids.js";
import { worktreeIdOf } from "../tasks/rules.js";
import { attachReviewerSession, canonicalBasis, autoAttachSession } from "../host/binding.js";
import {
  ctxBoard,
  headerFor,
  log,
  resolveRoot,
  sanitizeRoot,
  TAG,
} from "./context.js";
import { errJson, okJson, renderTaskTable, taskPayload } from "./render.js";
// Live binding: markLoaded() in the plugin setup updates it after this import.
import { loadedAt } from "../load-state.js";

export { taskPayload } from "./render.js";

export const HOOKS_STALE_WARNING =
  "board hooks.js changed after this module loaded; restart OpenCode before dispatching, or the task will not attach";

// True when hooks.js on disk is newer than the module instance that loaded it.
export function hooksStale(mtimeMs, loaded) {
  return Number.isFinite(mtimeMs) && mtimeMs > Number(loaded || 0) + 1000;
}

function taskBrief(task) {
  return task && task.brief ? String(task.brief) : null;
}

function absoluteBrief(task) {
  const brief = taskBrief(task);
  if (!brief) return null;
  if (path.isAbsolute(brief)) return brief;
  const base = task && task.worktree && task.worktree.path ? task.worktree.path : process.cwd();
  return path.resolve(base, brief);
}

export function normalizeList(v) {
  if (v == null || v === "") return [];
  if (Array.isArray(v)) return v.map((x) => String(x).trim()).filter(Boolean);
  return String(v)
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
}

export function briefTask(task) {
  if (!task) return {};
  return {
    id: task.id,
    status: task.status,
    agent: task.agent,
    title: task.title,
    deps: task.deps || [],
    attempts: task.attempts || 0,
    session_id: task.session_id || null,
    worktree: task.worktree ? task.worktree.path || task.worktree.id : null,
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

export function treeRows(tasks) {
  const rows = (tasks || []).map(briefTask);
  const byId = new Map(rows.map((r) => [r.id, r]));
  const children = new Map();
  const roots = [];
  for (const r of rows) {
    const parent = r.parent_task_id && byId.has(r.parent_task_id) ? r.parent_task_id : null;
    if (parent) {
      if (!children.has(parent)) children.set(parent, []);
      children.get(parent).push(r);
    } else {
      roots.push(r);
    }
  }
  const out = [];
  const seen = new Set();
  const walk = (row, depth) => {
    if (seen.has(row.id)) return;
    seen.add(row.id);
    out.push({ ...row, title: "  ".repeat(depth) + row.title });
    for (const child of children.get(row.id) || []) walk(child, depth + 1);
  };
  for (const r of roots) walk(r, 0);
  for (const r of rows) if (!seen.has(r.id)) walk(r, 0); // cycles / orphans
  return out;
}

export function taskCreateTool(deps, config) {
  return {
    name: "board_task_create",
    description:
      "Create a board task and return its stable header. The worktree id is derived, not created." +
      " Use as: create task, then subagent(agent=worker, prompt='[task;wt-task]\\n...')." +
      " brief_text is persisted by the board; a brief path alone writes nothing.",
    input: {
      type: "object",
      properties: {
        title: { type: "string", description: "One-line task title" },
        deps: {
          anyOf: [{ type: "array", items: { type: "string" } }, { type: "string" }],
          description: "Task ids that must be done first (array or comma-separated)",
        },
        brief: { type: "string", description: "Brief path, usually .opencode/swarm/briefs/<swarm>/<task>.md" },
        brief_text: { type: "string", maxLength: 16384, description: "Brief markdown written by the board into the canonical checkout" },
        agent: { type: "string", description: "Worker agent name (default worker)" },
        max_attempts: { type: "number", description: "Retry budget (default from config)" },
        files_touched: {
          anyOf: [{ type: "array", items: { type: "string" } }, { type: "string" }],
          description: "Declared write scope globs",
        },
        workspace: {
          type: "string",
          enum: ["git", "read", "direct", "shadow"],
          description: "Workspace mode: git (default), read, direct, or shadow",
        },
        shell: { type: "boolean", description: "Allow shell in direct mode (default false)" },
        parent_task_id: { type: "string", description: "Optional parent task id (metadata only)" },
        review_mode: { type: "string", enum: ["self", "subagent"], description: "Who reviews: self or subagent" },
        worktree_key: {
          type: "string",
          description: "Shared worktree key (problem slug): tasks with one key share one worktree path and branch",
        },
        role: {
          type: "string",
          description: "Recorded metadata (worker, reviewer, ...): permissions come from the session's bound role, never from this field",
        },
      },
      required: ["title"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const title = String((args && args.title) || "").trim();
      if (!title) return { content: errJson("`title` is required.") };
      const { root } = await ctxBoard(deps, context);
      const depsList = normalizeList(args && args.deps);
      const files = normalizeList(args && args.files_touched);
      const maxAttempts = Number(args && args.max_attempts);
      const parentTaskId = args && args.parent_task_id ? String(args.parent_task_id) : null;
      const task = await deps.tasks.create(root, {
        title,
        deps: depsList,
        brief: String((args && args.brief) || ""),
        agent: String((args && args.agent) || config.worker_agent || "worker"),
        max_attempts: Number.isFinite(maxAttempts) && maxAttempts > 0 ? Math.floor(maxAttempts) : config.max_attempts,
        files_touched: files,
        workspace: String((args && args.workspace) || "git"),
        shell: (args && args.shell) === true,
        parent_task_id: parentTaskId,
        review_mode: args && args.review_mode ? String(args.review_mode) : null,
        worktree_key: args && args.worktree_key ? String(args.worktree_key) : null,
        role: args && args.role ? String(args.role) : null,
        created_by: (context && context.sessionID) || null,
      });
      if (!task) return { content: errJson("Task creation failed.") };
      const briefText = String((args && args.brief_text) || "").trim();
      if (briefText) {
        // Briefs live in board state, not the watched config checkout.
        const abs = path.join(deps.store.dir, "briefs", sanitizeRoot(root), task.id + ".md");
        fs.mkdirSync(path.dirname(abs), { recursive: true });
        fs.writeFileSync(abs, briefText, "utf8");
        await deps.tasks.setBrief(root, task.id, abs);
        task.brief = abs;
      }
      const wtId = worktreeIdOf(task);
      const payload = {
        task_id: task.id,
        worktree_id: wtId,
        header: task.header || headerFor(task.id, wtId),
        status: task.status,
        brief: task.brief || null,
        workspace: task.workspace || "git",
      };
      try {
        const { mtimeMs } = fs.statSync(new URL("../hooks.js", import.meta.url));
        if (hooksStale(mtimeMs, loadedAt)) {
          payload.hooks_stale = true;
          payload.warning = HOOKS_STALE_WARNING;
          log("hooks.js is newer than the loaded board module; restart required", String(mtimeMs));
        }
      } catch {
        /* freshness check must never block creation */
      }
      return { content: okJson(payload) };
    },
  };
}

export function taskClaimTool(deps) {
  return {
    name: "board_task_claim",
    description:
      "Pre-create the worktree for a task (idempotent) and return the same stable header." +
      " Optional: admission_mode=auto creates it during the subagent hook instead.",
    input: {
      type: "object",
      properties: { task_id: { type: "string", description: "Task id from board_task_create" } },
      required: ["task_id"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const id = String((args && args.task_id) || "").trim();
      if (!id) return { content: errJson("`task_id` is required.") };
      const { root } = await ctxBoard(deps, context);
      const task = deps.tasks.get(root, id);
      if (!task) return { content: errJson("Unknown task '" + id + "'.") };
      let baseDir;
      try {
        baseDir = await canonicalBasis(deps, context && context.sessionID);
      } catch (e) {
        return { content: errJson("No canonical directory: " + String((e && e.message) || e)) };
      }
      const claimed = await deps.tasks.claim(root, id, { baseDir });
      return { content: okJson(taskPayload(claimed)) };
    },
  };
}

export function taskAttachTool(deps) {
  return {
    name: "board_task_attach",
    description:
      "Fallback for a missing auto-attach, not the first action. The board attaches a" +
      " dispatched child automatically; call this only when a tool returns NOT ATTACHED." +
      " Binds the board, moves this session into the task worktree, grants worktree-scoped" +
      " writes, marks the task attached/running, and posts the ACK once." +
      " Call with the header from the BOARD BLOCK.",
    input: {
      type: "object",
      properties: {
        header: { type: "string", description: "[<task-id>;<worktree-id>] from the prompt" },
        role: {
          type: "string",
          enum: ["worker", "reviewer"],
          description: "reviewer takes the review seat; it never touches session_id, attach, or worktree",
        },
      },
      required: ["header"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const sessionID = (context && context.sessionID) || "";
      if (!sessionID) return { content: errJson("board_task_attach needs a session id.") };
      const parsed = parseHeader((args && args.header) || "");
      if (!parsed.ok)
        return { content: errJson("`header` must be exactly [<task-id>;<worktree-id>] on the first line.") };
      const root = await resolveRoot(deps.ctx, sessionID, deps.store);
      if (args && args.role === "reviewer") {
        if (!root || root === "default") return { content: errJson("No board root for this session.") };
        const current = deps.tasks.get(root, parsed.taskId);
        if (!current) return { content: errJson("Unknown task '" + parsed.taskId + "'.") };
        if (String(current.status) !== "review")
          return { content: errJson("reviewer seat requires status review (got " + current.status + ")") };
        const res = await attachReviewerSession(deps, {
          root,
          taskId: parsed.taskId,
          sessionID,
          header: (args && args.header) || "",
        });
        if (!res.ok) return { content: errJson(res.error) };
        const task = res.task || {};
        return {
          content: okJson({
            ok: true,
            role: "reviewer",
            task_id: parsed.taskId,
            worktree_id: worktreeIdOf(task, parsed.taskId),
            worktree: res.worktree || (task.worktree && task.worktree.path) || null,
            workspace: task.workspace || "git",
            brief: absoluteBrief(task),
            status: "review",
            review_state: task.review_state || "active",
            review_deadline_at: task.review_deadline_at || null,
            protocol: "Attached as reviewer. Verdict with board_verdict; a RESULT from this seat never transitions the task.",
          }),
        };
      }
      const result = await autoAttachSession(deps, {
        root,
        taskId: parsed.taskId,
        sessionID,
        header: (args && args.header) || "",
        postAck: true,
      });
      if (!result.ok) return { content: errJson(result.error) };
      const task = deps.tasks.get(root, parsed.taskId) || result.task;
      const brief = absoluteBrief(result.task || task);
      return {
        content: okJson({
          ok: true,
          ...(result.already ? { already: true } : {}),
          task_id: parsed.taskId,
          worktree_id: worktreeIdOf(result.task, parsed.taskId),
          worktree: result.worktree || (result.task && result.task.worktree && result.task.worktree.path) || null,
          workspace: task.workspace || "git",
          brief,
          status: result.task ? result.task.status : "running",
          protocol: "ACK is posted by the board; do not duplicate it. STATUS every 2 tool calls or 2 min. ASK on the first blocker. RESULT to ALL.",
        }),
      };
    },
  };
}

export function taskListTool(deps) {
  return {
    name: "board_task_list",
    description: "Compact table of board tasks. Optional filter by status, agent, or task ids.",
    input: {
      type: "object",
      properties: {
        status: { type: "string", description: "Filter by task status" },
        agent: { type: "string", description: "Filter by agent" },
        task_id: { type: "string", description: "One task id" },
        tree: { type: "boolean", description: "Group children under parent_task_id and indent (metadata only)" },
      },
      additionalProperties: false,
    },
    async execute(args, context) {
      const { root } = await ctxBoard(deps, context);
      const filter = {};
      if (args && args.status) filter.status = String(args.status);
      if (args && args.agent) filter.agent = String(args.agent);
      if (args && args.task_id) filter.id = String(args.task_id);
      const list = deps.tasks.list(root, filter);
      if (args && args.tree === true) return { content: renderTaskTable(treeRows(list), deps) };
      const rows = list.map(briefTask);
      return { content: renderTaskTable(rows, deps) };
    },
  };
}

export function taskResumeTool(deps) {
  return {
    name: "board_task_resume",
    description: "Main only: move a stalled/failed/waiting/blocked task back to ready for a new attempt.",
    input: {
      type: "object",
      properties: {
        task_id: { type: "string", description: "Task id" },
        note: { type: "string", description: "Optional note for the new attempt" },
      },
      required: ["task_id"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const sessionID = (context && context.sessionID) || "";
      const root = await resolveRoot(deps.ctx, sessionID, deps.store);
      if (!deps.store.isCallerAuthorized(root, sessionID))
        return { content: errJson("Only the root ('main') session can resume tasks. Call board_read first.") };
      const id = String((args && args.task_id) || "").trim();
      if (!id) return { content: errJson("`task_id` is required.") };
      const task = deps.tasks.get(root, id);
      if (!task) return { content: errJson("Unknown task '" + id + "'.") };
      if (!["stalled", "failed", "waiting", "blocked", "review"].includes(task.status))
        return { content: errJson("Task '" + id + "' is " + task.status + "; resume only applies to stalled/failed/waiting/blocked/review.") };
      const note = String((args && args.note) || "");
      const patch = { session_id: null, attempts: (task.attempts || 0) + 1 };
      if (note) patch.resume_note = note;
      const next = await deps.tasks.transition(root, id, "ready", patch);
      return { content: okJson(taskPayload(next)) };
    },
  };
}

export function taskCancelTool(deps) {
  return {
    name: "board_task_cancel",
    description: "Main only: stop a task and its session. Keeps the worktree unless you call board_worktree_remove.",
    input: {
      type: "object",
      properties: {
        task_id: { type: "string", description: "Task id" },
        reason: { type: "string", description: "Why the task is being cancelled" },
      },
      required: ["task_id", "reason"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const sessionID = (context && context.sessionID) || "";
      const root = await resolveRoot(deps.ctx, sessionID, deps.store);
      if (!deps.store.isCallerAuthorized(root, sessionID))
        return { content: errJson("Only the root ('main') session can cancel tasks. Call board_read first.") };
      const id = String((args && args.task_id) || "").trim();
      const reason = String((args && args.reason) || "").trim();
      if (!id || !reason) return { content: errJson("`task_id` and `reason` are required.") };
      const task = deps.tasks.get(root, id);
      if (!task) return { content: errJson("Unknown task '" + id + "'.") };
      if (task.session_id) {
        try {
          const api = deps.ctx && deps.ctx.session;
          if (api && typeof api.interrupt === "function")
            await api.interrupt({ sessionID: task.session_id, resume: false });
        } catch (e) {
          log("interrupt on cancel failed", String((e && e.message) || e));
        }
      }
      const next = await deps.tasks.transition(root, id, "cancelled", {
        cancel_reason: reason,
        ended_at: Date.now(),
      });
      return { content: okJson(taskPayload(next)) };
    },
  };
}

// "Main" for a root: the root itself, a top-level session bound to it, or its
// recorded owner. Falls back to equality-only (then refusal) without a lookup.
async function callerIsMain(deps, root, caller) {
  if (!caller) return false;
  if (typeof deps.store.isCallerMain !== "function") return caller === String(root);
  const getSession = async (sessionID) => {
    const api = deps.ctx && deps.ctx.session;
    if (!api || typeof api.get !== "function") return null;
    return api.get({ sessionID });
  };
  return deps.store.isCallerMain(root, caller, getSession);
}

export function taskVerdictTool(deps) {
  return {
    name: "board_verdict",
    description: "Main only: mark a reviewed task done or send it back for rework, with evidence.",
    input: {
      type: "object",
      properties: {
        task_id: { type: "string", description: "Task id" },
        verdict: { type: "string", enum: ["done", "rework"], description: "Verdict" },
        evidence: { type: "string", description: "Integration/test evidence or rework instructions" },
      },
      required: ["task_id", "verdict", "evidence"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const sessionID = (context && context.sessionID) || "";
      const root = await resolveRoot(deps.ctx, sessionID, deps.store);
      const id = String((args && args.task_id) || "").trim();
      const verdict = String((args && args.verdict) || "");
      const evidence = String((args && args.evidence) || "").trim();
      if (!id || !evidence) return { content: errJson("`task_id` and `evidence` are required."), isError: true };
      if (verdict !== "done" && verdict !== "rework")
        return { content: errJson("`verdict` must be 'done' or 'rework'."), isError: true };
      const task = deps.tasks.get(root, id);
      if (!task) return { content: errJson("Unknown task '" + id + "'."), isError: true };
      const caller = String(sessionID || "");
      const isRoot = caller !== "" && caller === String(root);
      const isWorker = task.session_id != null && String(task.session_id) === caller;
      const isMain = !isWorker && (await callerIsMain(deps, root, caller));
      const isMainAuthority = isRoot || isMain;
      const seats = [];
      if (task.reviewer_session_id != null) seats.push(String(task.reviewer_session_id));
      if (Array.isArray(task.reviewer_session_ids))
        for (const seat of task.reviewer_session_ids) seats.push(String(seat));
      const isSeated = !isWorker && seats.includes(caller);
      // A participant bound to the root may not act as main; only a seat on
      // this task lets it verdict.
      const isBound =
        typeof deps.store.isSessionBoundToRoot === "function" &&
        deps.store.isSessionBoundToRoot(root, caller);
      // Main fills the seat only when no reviewer is seated and review is requested.
      const isMainFallback =
        !isRoot &&
        !isWorker &&
        !isSeated &&
        !isBound &&
        task.reviewer_session_id == null &&
        String(task.review_state || "none") === "requested" &&
        typeof deps.store.isCallerAuthorized === "function" &&
        deps.store.isCallerAuthorized(root, caller);
      if (!isMainAuthority && !isSeated && !isMainFallback)
        return {
          content: errJson(
            "Only the assigned reviewer, or the root ('main') session, can issue a verdict; a task's own worker cannot verdict itself.",
          ),
          isError: true,
        };
      if (task.status !== "review")
        return { content: errJson("Task '" + id + "' is " + task.status + ", not review."), isError: true };
      const state = String(task.review_state || "none");
      if (!isMainAuthority && state !== "active" && !(state === "requested" && (task.review_mode === "self" || isMainFallback)))
        return { content: errJson("Task '" + id + "' review is " + state + "; no verdict is due."), isError: true };
      const now = Date.now();
      let next;
      if (verdict === "done") {
        next = await deps.tasks.transition(root, id, "done", {
          evidence,
          ended_at: now,
          last_verdict: "done",
          review_state: "none",
          reviewer_session_id: null,
          review_deadline_at: null,
        });
        try {
          if (typeof deps.tasks.promoteReady === "function") await deps.tasks.promoteReady(root);
        } catch {
          /* best effort */
        }
      } else {
        next = await deps.tasks.transition(root, id, "ready", {
          evidence,
          last_verdict: "rework",
          review_state: "rework",
          reviewer_session_id: null,
          review_deadline_at: null,
          review_round: (Number(task.review_round) || 0) + 1,
          session_id: null,
        });
      }
      return { content: okJson(taskPayload(next)) };
    },
  };
}
