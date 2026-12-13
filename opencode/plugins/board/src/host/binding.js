// Root binding and session/worktree binding helpers. Depends on tool plumbing
// (context) but not on any tool handler, so admission.js can import it directly.
import path from "node:path";
import { headerFor, worktreeIdFor } from "../ids.js";
import {
  headerOk,
  join,
  log,
  newId,
  normalizeBoard,
  readBind,
  resolveRoot,
  resolveRootSync,
  resetRootCache,
  rootCache,
  sanitizeRoot,
  senderOf,
  withStoreLock,
  writeBind,
} from "../tools/context.js";

export { resolveRoot, resolveRootSync, resetRootCache, sanitizeRoot };

async function sessionDirectory(ctx, sessionID) {
  if (!ctx || !ctx.session || typeof ctx.session.get !== "function" || !sessionID) return null;
  try {
    const s = await ctx.session.get({ sessionID });
    const inner = s && s.data && typeof s.data === "object" ? s.data : s;
    if (!inner || typeof inner !== "object") return null;
    const dir = inner.directory || (inner.location && inner.location.directory) || null;
    return dir ? String(dir) : null;
  } catch {
    return null;
  }
}

/**
 * Canonical checkout for brief persistence. ctx.directory is the host process
 * cwd, not where the session lives, so it is deliberately never consulted.
 * Fails closed (throws) when nothing absolute resolves.
 */
export async function canonicalBasis(deps, sessionID) {
  const cfg = (deps && deps.config) || {};
  let dir =
    cfg.canonical_dir ||
    cfg.checkout ||
    (await sessionDirectory(deps && deps.ctx, sessionID)) ||
    process.cwd();
  dir = String(dir || "");
  if (!dir || !path.isAbsolute(dir)) {
    throw new Error("canonicalBasis: no absolute canonical directory resolved");
  }
  return dir;
}

function scopeGlobs(directory, files) {
  const dir = String(directory || "").replace(/\\/g, "/").replace(/\/+$/, "");
  if (!dir) return [];
  return (Array.isArray(files) ? files : [])
    .map((f) => String(f || "").replace(/\\/g, "/").replace(/^\.?\//, "").replace(/\/+$/, ""))
    .filter(Boolean)
    .map((f) => dir + "/" + f);
}

export function worktreePermissions(directory, mode = "git", files = [], opts = {}) {
  const dir = String(directory || "").replace(/\\/g, "/").replace(/\/+$/, "");
  const glob = dir ? dir + "/**" : null;
  const rules = [
    { action: "read", resource: "*", effect: "allow" },
    { action: "glob", resource: "*", effect: "allow" },
    { action: "grep", resource: "*", effect: "allow" },
    { action: "webfetch", resource: "*", effect: "deny" },
    { action: "websearch", resource: "*", effect: "deny" },
  ];

  if (mode === "read") {
    rules.push(
      { action: "edit", resource: "*", effect: "deny" },
      { action: "write", resource: "*", effect: "deny" },
      { action: "patch", resource: "*", effect: "deny" },
      { action: "shell", resource: "*", effect: "deny" },
    );
    return rules;
  }

  if (mode === "direct") {
    for (const resource of scopeGlobs(directory, files)) {
      rules.push(
        { action: "edit", resource, effect: "allow" },
        { action: "write", resource, effect: "allow" },
        { action: "patch", resource, effect: "allow" },
      );
    }
    rules.push({ action: "shell", resource: "*", effect: opts.shell === true ? "allow" : "deny" });
    return rules;
  }

  if (glob) {
    rules.push(
      { action: "edit", resource: glob, effect: "allow" },
      { action: "write", resource: glob, effect: "allow" },
      { action: "patch", resource: glob, effect: "allow" },
    );
  }
  return rules;
}

/**
 * Attach a dispatched child session deterministically: bind the board, move it
 * into the worktree (git/shadow), grant scoped writes, mark the task attached,
 * and post the ACK once. Shared by board_task_attach and the host hook.
 */
export async function autoAttachSession(deps, opts = {}) {
  if (opts && opts.role === "reviewer") return attachReviewerSession(deps, opts);
  const { root, taskId, sessionID, header, postAck = true } = opts;
  if (!sessionID) return { ok: false, error: "autoAttachSession needs a session id." };
  if (sessionID === root)
    return {
      ok: false,
      error:
        "refusing to attach the board root session: attaching would apply worktree permissions to the router. Dispatch a worker session instead.",
    };
  const task = deps.tasks.get(root, taskId);
  if (!task) return { ok: false, error: "Unknown task '" + taskId + "'." };
  if (header) {
    const h = headerOk(task, header);
    if (!h.ok) return { ok: false, error: h.reason };
  }
  if (task.session_id === sessionID && task.attached === true)
    return { ok: true, already: true, linked: true, task };
  if (task.session_id && task.session_id !== sessionID)
    return { ok: false, error: "This task is already bound to another session. Header is the identity; do not re-attach." };

  // Link the child before permissions: if claim/move/update fails, the task must
  // still carry the session id so the STATUS gate and digest can find it.
  await deps.tasks.bindSession(root, taskId, sessionID);
  const latestTask = () => {
    try {
      return deps.tasks.get(root, taskId) || null;
    } catch {
      return null;
    }
  };

  let directory;
  let claimed;
  let mode;
  try {
    mode =
      task.workspace === "read" || task.workspace === "direct" || task.workspace === "shadow"
        ? task.workspace
        : "git";
    const baseDir = await canonicalBasis(deps, sessionID);
    claimed = await deps.tasks.claim(root, taskId, { baseDir });
    const wt = claimed && claimed.worktree;
    if (!wt || !wt.path)
      return { ok: false, linked: true, error: "Task has no worktree yet; claim the task before attaching.", task: latestTask() || claimed };
    directory = wt.path;
    const sessionApi = deps.ctx && deps.ctx.session;
    if ((mode === "git" || mode === "shadow") && (!sessionApi || typeof sessionApi.move !== "function"))
      return { ok: false, linked: true, error: "session.move is unavailable in this host.", task: latestTask() || claimed };
    if (!sessionApi || typeof sessionApi.update !== "function")
      return { ok: false, linked: true, error: "session.update is unavailable in this host.", task: latestTask() || claimed };

    if (mode === "git" || mode === "shadow") await sessionApi.move({ sessionID, directory });
    await sessionApi.update({
      sessionID,
      permissions: worktreePermissions(directory, mode, task.files_touched, {
        shell: task.shell === true,
      }),
    });
    const bound = await deps.tasks.attach(root, taskId, sessionID);

    if (deps.liveness && typeof deps.liveness.seed === "function") {
      deps.liveness.seed(sessionID, {
        root,
        taskId,
        worktreeId: (bound && bound.worktree && bound.worktree.id) || worktreeIdFor(taskId),
        attached: true,
        status: (bound && bound.status) || "running",
        lastPostAt: bound && bound.last_post_at,
      });
    }

    const bind = readBind(deps.store);
    bind[sanitizeRoot(sessionID)] = root;
    writeBind(deps.store, bind);
    rootCache.set(sessionID, root);

    let ackPosted = false;
    if (postAck) {
      try {
        ackPosted = await postAutoAck(deps, { root, taskId, sessionID, task: bound || claimed });
      } catch (e) {
        log("auto attach ack failed", String((e && e.message) || e));
      }
    }
    return { ok: true, linked: true, task: bound || claimed, worktree: directory, ackPosted };
  } catch (e) {
    return {
      ok: false,
      linked: true,
      error: String((e && e.message) || e),
      task: latestTask() || claimed || null,
    };
  }
}

/**
 * Attach a reviewer seat. Read-only permissions and a board bind only: never
 * session.move, never a worktree claim, never session_id/attached/worktree.
 * Idempotent for the same reviewer; a second live reviewer is refused.
 */
export async function attachReviewerSession(deps, opts = {}) {
  const { root, taskId, sessionID, header } = opts;
  if (!sessionID) return { ok: false, error: "reviewer attach needs a session id." };
  if (sessionID === root)
    return { ok: false, error: "refusing to seat the board root session as a reviewer." };
  const task = deps.tasks.get(root, taskId);
  if (!task) return { ok: false, error: "Unknown task '" + taskId + "'." };
  const sid = String(sessionID);
  // Review is independent by construction: a session bound to the task as a
  // worker (current or any earlier attempt) never takes its review seat.
  const workerSessions = [task.session_id, ...(Array.isArray(task.session_ids) ? task.session_ids : [])]
    .filter((id) => id != null && id !== "")
    .map(String);
  if (workerSessions.includes(sid))
    return {
      ok: false,
      error:
        "Self-review refused: session '" +
        sid +
        "' is a worker session on task '" +
        taskId +
        "'; seat an independent reviewer.",
    };
  if (String(task.status) !== "review")
    return { ok: false, error: "A reviewer seat requires the task status to be review." };
  if (header) {
    const h = headerOk(task, header);
    if (!h.ok) return { ok: false, error: h.reason };
  }

  const previous = task.reviewer_session_id ? String(task.reviewer_session_id) : null;
  if (previous && previous !== sid && (task.review_state === "requested" || task.review_state === "active"))
    return { ok: false, error: "This task already has a reviewer; wait for its verdict." };

  const sessionApi = deps.ctx && deps.ctx.session;
  if (!sessionApi || typeof sessionApi.update !== "function")
    return { ok: false, error: "session.update is unavailable in this host." };
  let directory = task.worktree && task.worktree.path;
  if (!directory) {
    try {
      directory = await canonicalBasis(deps, sid);
    } catch (e) {
      return { ok: false, error: String((e && e.message) || e) };
    }
  }

  try {
    await sessionApi.update({ sessionID: sid, permissions: worktreePermissions(directory, "read") });
    const seatIds = Array.isArray(task.reviewer_session_ids) ? task.reviewer_session_ids.map(String) : [];
    if (!seatIds.includes(sid)) seatIds.push(sid);
    const reviewState = task.review_state === "requested" || task.review_state === "none" ? "active" : task.review_state;
    let bound = task;
    if (typeof deps.tasks.transition === "function") {
      bound = await deps.tasks.transition(root, taskId, "review", {
        reviewer_session_id: sid,
        reviewer_session_ids: seatIds,
        review_state: reviewState,
        review_started_at: task.review_started_at || Date.now(),
      });
    }
    const bind = readBind(deps.store);
    bind[sanitizeRoot(sid)] = root;
    writeBind(deps.store, bind);
    rootCache.set(sid, root);
    return { ok: true, role: "reviewer", already: previous === sid, task: bound || task, worktree: directory };
  } catch (e) {
    return { ok: false, error: String((e && e.message) || e) };
  }
}

/** Post the one ACK for this task+session unless it is already on the board. */
async function postAutoAck(deps, { root, taskId, sessionID, task }) {
  const wtId = (task && task.worktree && task.worktree.id) || worktreeIdFor(taskId);
  const body = headerFor(taskId, wtId) + " ACK: brief received";
  const from = senderOf(root, sessionID);
  return withStoreLock(deps.store, root, async () => {
    const board = normalizeBoard(deps.store.readBoard(root), root);
    const acked = board.messages
      .slice(-200)
      .some((m) => m && m.from === from && m.task_id === taskId && m.body === body);
    if (acked) return false;
    const seq = board.next_seq;
    const msg = {
      id: newId(seq),
      seq,
      from,
      to: "ALL",
      type: "INFO",
      body,
      reply_to: null,
      ts: Date.now(),
      task_id: taskId,
    };
    board.next_seq = seq + 1;
    board.messages.push(msg);
    board.dedupe[from + "|auto-ack|" + taskId] = msg.id;
    join(board, from);
    deps.store.writeBoard(root, board);
    if (deps.tasks && typeof deps.tasks.addPost === "function") {
      try {
        await deps.tasks.addPost(root, taskId, { type: "INFO", seq, at: msg.ts });
      } catch {
        /* progress bookkeeping is best-effort */
      }
    }
    return true;
  });
}
