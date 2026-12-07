// Admission hook: the only dispatch path for subagents (any agent).
// Validates the header, reserves a slot, prepares the worktree + brief,
// and rewrites the prompt with header + BOARD BLOCK + original body.
//
// No @opencode/plugin import. No direct ctx.session calls.

import path from "node:path";
import fs from "node:fs";
import { parseHeader } from "../ids.js";
// Cache-busted so binding edits reload with admission (index.js is not
// re-evaluated on hot reload).
const { canonicalBasis } = await import(new URL("../host/binding.js?rev=" + Date.now(), import.meta.url).href);
import { reviewWakeText } from "../gates/review-policy.js";
import { boardBlock, safeBriefRel, copyBrief, copyAbsoluteBrief } from "./brief.js";
import { extractSessionId, completedResult } from "./result.js";

const DEFAULTS = {
  worker_agent: "worker",
  admission_mode: "auto",
  root: null,
};

// Thrown when the dispatch path has no usable task store. hooks.js turns this
// into a ToolError refusal; it must never fall through to a silent spawn.
export const ADMISSION_UNAVAILABLE = "board admission unavailable; restart OpenCode";

export class AdmissionUnavailableError extends Error {
  constructor(missing = []) {
    super(ADMISSION_UNAVAILABLE);
    this.name = "AdmissionUnavailableError";
    this.code = "EADMISSIONUNAVAILABLE";
    this.missing = missing;
  }
}

// Reload-safe module load: index.js is not re-evaluated on hot reload, so the
// cached admission module goes stale. Re-import at most every 5s; a failed
// re-import keeps the last good module instead of disabling admission.
let admissionModule = null;
let admissionLoadedAt = 0;
export const ADMISSION_TTL_MS = 5000;

export async function loadAdmission({ importModule, now = Date.now() } = {}) {
  if (admissionModule && now - admissionLoadedAt < ADMISSION_TTL_MS) return admissionModule;
  const load = typeof importModule === "function" ? importModule : (href) => import(href);
  try {
    const mod = await load(new URL("./index.js?rev=" + now, import.meta.url).href);
    if (!mod || typeof mod.createAdmission !== "function") {
      throw new Error("admission module does not export createAdmission");
    }
    admissionModule = mod;
    admissionLoadedAt = now;
    return mod;
  } catch (err) {
    if (admissionModule) return admissionModule;
    throw err instanceof AdmissionUnavailableError ? err : new AdmissionUnavailableError(["module"]);
  }
}

// Dispatches admitted on a parent session, keyed by that parent's session id.
// The child's first execute.before resolves its parent chain and consumes the
// entry, so attach never depends on parsing the subagent result.
const pendingDispatch = new Map();
const PENDING_TTL_MS = 10 * 60 * 1000;

export function setPending(key, entry) {
  if (key == null || !entry) return;
  pendingDispatch.set(String(key), entry);
}

export function getPending(key) {
  return pendingDispatch.get(String(key)) || null;
}

export function takePendingForParent(parentId) {
  const key = String(parentId);
  const entry = pendingDispatch.get(key);
  if (entry) pendingDispatch.delete(key);
  return entry || null;
}

export function prunePending(now = Date.now()) {
  let removed = 0;
  for (const [key, entry] of pendingDispatch) {
    if (!entry || now - entry.at > PENDING_TTL_MS) {
      pendingDispatch.delete(key);
      removed += 1;
    }
  }
  return removed;
}

export function hasPending() {
  return pendingDispatch.size > 0;
}

// config.root is the explicit override; the plugin resolves the real root from
// the session bind and passes it on the event. Never invent "main".
function resolveRoot(config, event) {
  const input = (event && event.input) || {};
  return config.root || (event && (event.root || event.boardRoot)) || input.root || null;
}

// session_prompt passes its body as input.text; everything else as input.prompt.
function textOf(input) {
  const value = input || {};
  if (typeof value.prompt === "string") return value.prompt;
  if (typeof value.text === "string") return value.text;
  return "";
}

// Mirrors hooks.js isDispatch: subagent and session_prompt are always dispatch
// primitives; any other tool dispatches when one of its first five non-empty
// prompt/text lines is a header. Keeping it in sync stops admission from being
// skipped (and the child spawned unattended).
const DISPATCH_LINE = /^\[[a-z0-9-]+;wt-[a-z0-9-]+\]/;

function headerInFirstFive(text) {
  let seen = 0;
  for (const line of String(text || "").split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    if (DISPATCH_LINE.test(trimmed)) return true;
    seen += 1;
    if (seen >= 5) break;
  }
  return false;
}

function isDispatchEvent(event, input) {
  if (!event) return false;
  if (event.tool === "subagent" || event.tool === "session_prompt") return true;
  if (event.isDispatch === true) return true;
  return headerInFirstFive(textOf(input));
}

function refusal(reason, hint) {
  const why = String(reason || "not admitted").trim();
  const help =
    hint ||
    "Every subagent prompt must start with [<task-id>;<worktree-id>]. Create the task first with board_task_create, then dispatch again." +
      " If this session is an unbound child, call board_attach(root) with the parent's board root first.";
  return { block: true, content: `[board] ADMISSION REFUSED: ${why}. ${help}` };
}

export function createAdmission({ ctx, store, tasks, config = {}, wake, digestCache } = {}) {
  const cfg = { ...DEFAULTS, ...config };
  const parse = typeof cfg.parseHeader === "function" ? cfg.parseHeader : parseHeader;

  function remember(sessionId, patch) {
    if (!digestCache || typeof digestCache.set !== "function" || !sessionId) return;
    let previous = {};
    try {
      if (typeof digestCache.get === "function") previous = digestCache.get(sessionId) || {};
    } catch {
      previous = {};
    }
    digestCache.set(sessionId, { ...previous, ...patch });
  }

  async function beforeTool(event) {
    if (!event) return undefined;
    const input = event.input || {};

    const parsed = parse(textOf(input));
    // Subagent and session_prompt are always gated; any other tool only when
    // its prompt carries a header, so a renamed dispatch tool still admits.
    const dispatch = isDispatchEvent(event, input);
    if (!dispatch) {
      return undefined;
    }
    if (!parsed || !parsed.ok) {
      return refusal((parsed && parsed.reason) || "missing or invalid header");
    }

    const root = resolveRoot(cfg, event);
    if (!root) return refusal("board root not resolved", "Call board_attach(root) in the main session first.");

    // A reviewer dispatch seats the child; it never admits or claims as a worker.
    if (event.tool === "subagent" && String(input.agent || "") === "reviewer") {
      const task =
        typeof tasks.get === "function"
          ? await tasks.get(root, parsed.taskId)
          : tasks.list(root, {}).find((t) => t && t.id === parsed.taskId);
      if (!task) return refusal("reviewer dispatch names an unknown task");
      if (String(task.status) !== "review") return refusal("reviewer dispatch requires a task in review");
      prunePending();
      setPending(event.sessionID, {
        taskId: parsed.taskId,
        root,
        worktreeId: (task.worktree && task.worktree.id) || parsed.worktreeId,
        role: "reviewer",
        at: Date.now(),
      });
      return { reviewer: true, role: "reviewer", taskId: parsed.taskId, root };
    }

    // A valid dispatch with no task store cannot be admitted. Throw instead of
    // returning undefined (which hooks.js would treat as "admitted").
    const missing = [];
    if (!tasks || typeof tasks.admit !== "function") missing.push("tasks.admit");
    if (missing.length) throw new AdmissionUnavailableError(missing);
    const headerLine = `[${parsed.taskId};${parsed.worktreeId}]`;
    let admitted;
    try {
      admitted = await tasks.admit(root, headerLine, event.sessionID);
    } catch (err) {
      // Lock contention is transient: retry once before surfacing the refusal.
      if (err && err.code === "ELOCKED") {
        await new Promise((resolve) => setTimeout(resolve, 50));
        try {
          admitted = await tasks.admit(root, headerLine, event.sessionID);
        } catch (retryErr) {
          return refusal("admission error", retryErr && retryErr.message ? retryErr.message : String(retryErr));
        }
      } else {
        return refusal("admission error", err && err.message ? err.message : String(err));
      }
    }
    if (!admitted || !admitted.ok) {
      const reason = (admitted && admitted.reason) || "not admitted";
      const hint = /caller not allowed/.test(reason)
        ? "This session is not bound to the board root. Call board_attach(root=\"" +
          root +
          "\") in this session, then dispatch again."
        : undefined;
      return refusal(reason, hint);
    }

    const taskId = (admitted.task && admitted.task.id) || parsed.taskId;
    const worktreeId = (admitted.task && admitted.task.worktree && admitted.task.worktree.id) || parsed.worktreeId;
    const workspace = (admitted.task && admitted.task.workspace) || "git";
    let baseDir;
    try {
      baseDir = await canonicalBasis({ config: cfg, ctx }, event.sessionID);
    } catch (err) {
      try {
        if (typeof tasks.release === "function") await tasks.release(root, taskId);
      } catch {
        /* best-effort */
      }
      return refusal("canonical directory unresolved", err && err.message ? err.message : String(err));
    }

    const manual = cfg.admission_mode === "manual";
    let task;
    if (manual) {
      const wt = admitted.task && admitted.task.worktree;
      if (!wt || !wt.path) {
        try {
          if (typeof tasks.release === "function") await tasks.release(root, taskId);
        } catch {
          /* best-effort */
        }
        return refusal(
          "manual admission requires board_task_claim",
          "Run board_task_claim for this task first, then dispatch again.",
        );
      }
      // Manual mode trusts the worktree the caller already claimed.
      task = admitted.task;
    } else {
      try {
        task = await tasks.claim(root, taskId, { workspace, baseDir });
      } catch (err) {
        try {
          if (typeof tasks.release === "function") await tasks.release(root, taskId);
        } catch {
          /* slot release is best-effort */
        }
        return refusal("worktree claim failed", err && err.message ? err.message : String(err));
      }
    }

    const worktree = (task && task.worktree) || (admitted.task && admitted.task.worktree) || null;
    const worktreePath = worktree && worktree.path;
    if (!worktreePath) {
      try {
        if (typeof tasks.release === "function") await tasks.release(root, taskId);
      } catch {
        /* best-effort */
      }
      return refusal("worktree unavailable", "tasks.claim did not return a worktree path.");
    }

    const briefValue = (task && task.brief) || (admitted.task && admitted.task.brief);
    // read/direct work in place: the brief already lives in the canonical checkout.
    const inPlace = workspace === "read" || workspace === "direct";
    let copied;
    if (typeof briefValue === "string" && path.isAbsolute(briefValue)) {
      // New tasks: brief lives in board state; absolute path.
      if (inPlace) {
        copied = { copied: false, dest: briefValue, source: briefValue, missing: !fs.existsSync(briefValue) };
      } else {
        copied = copyAbsoluteBrief(briefValue, worktreePath, `.opencode/swarm/briefs/${root}/${taskId}.md`);
      }
    } else {
      // Old tasks: brief is relative to the canonical checkout.
      const briefRel = safeBriefRel(root, taskId, briefValue);
      if (inPlace) {
        const dest = path.resolve(baseDir, briefRel);
        copied = { copied: false, dest, source: dest, missing: !fs.existsSync(dest) };
      } else {
        copied = copyBrief({ canonicalDir: baseDir, worktreePath, briefRel });
      }
    }
    const briefMissing = copied.missing === true;
    const briefPath = briefMissing ? copied.source : copied.dest;

    const header = `[${taskId};${worktreeId}]`;
    const rewritten = `${header}\n${boardBlock({
      root,
      taskId,
      worktreeId,
      worktreePath,
      briefPath,
      briefMissing,
      header,
      workspace,
    })}\n${parsed.rest || ""}`;
    if (event.tool === "session_prompt") {
      input.text = rewritten;
    } else {
      input.prompt = rewritten;
    }

    remember(event.sessionID, {
      taskId,
      worktreeId,
      worktreePath,
      briefPath,
      status: "dispatching",
      attached: false,
      root,
      workspace,
      briefCopied: copied.copied,
      briefMissing,
    });

    // Claim succeeded and the prompt is rewritten: remember this dispatch on the
    // parent so the child's first tool call can attach without the result.
    prunePending();
    setPending(event.sessionID, { taskId, root, worktreeId, at: Date.now() });

    return undefined;
  }

  async function afterTool(event) {
    if (!event) return undefined;
    const input = event.input || {};
    const parsed = parse(textOf(input));
    const dispatch = isDispatchEvent(event, input);
    if (!dispatch) return undefined;
    const taskId = event.taskId || (parsed && parsed.ok ? parsed.taskId : null);
    if (!taskId) return undefined;

    const root = resolveRoot(cfg, event);
    if (!root) return undefined;
    const failed = event.status === "failed" || event.status === "error" || Boolean(event.error);

    if (failed) {
      try {
        if (typeof tasks.release === "function") await tasks.release(root, taskId);
      } catch {
        /* best-effort */
      }
      return undefined;
    }

    const sessionId = extractSessionId(event.result);
    // A background subagent returns status "completed" at dispatch time while the
    // child is still running; only treat it as finished when the result itself
    // reports completion, or when there is no session to keep tracking.
    const completed = completedResult(event.result) || (event.status === "completed" && !sessionId);

    // Bind before the transition: once the task is "review" bindSession refuses,
    // but the child session id must still be recorded on the task.
    if (sessionId) {
      try {
        await tasks.bindSession(root, taskId, sessionId);
      } catch {
        /* admission already reserved the slot; a bind failure is surfaced by liveness */
      }
    }

    // A completed foreground subagent never emits session.idle, so its task
    // would stay "running" forever; move it to review instead. event.status is
    // authoritative even when the result carries no parseable session id.
    let status = "running";
    if (completed) {
      const current = typeof tasks.get === "function" ? await tasks.get(root, taskId) : null;
      const currentStatus = current && current.status;
      if (current && current.kind === "review" && currentStatus === "review") {
        status = "review";
      } else if (currentStatus === "dispatching" || currentStatus === "running") {
        try {
          await tasks.transition(root, taskId, "review", { last_post_at: Date.now() });
          status = "review";
          if (typeof wake === "function") {
            try {
              const task = (typeof tasks.get === "function" ? await tasks.get(root, taskId) : null) || current;
              const target = (task && (task.created_by || task.dispatched_by)) || root;
              await wake(target, reviewWakeText(task));
            } catch {
              /* a failed wake must never fail the transition */
            }
          }
        } catch {
          /* a transition failure leaves the task running; liveness still reports it */
        }
      }
    }
    if (!sessionId) return undefined;

    remember(sessionId, { taskId, status });
    if (digestCache && typeof digestCache.set === "function" && typeof digestCache.get === "function") {
      const previous = digestCache.get(sessionId) || {};
      digestCache.set(sessionId, { ...previous, sessionId, taskId, status });
    }
    return { root, taskId, sessionId, status };
  }

  return { beforeTool, afterTool, setPending, getPending, takePendingForParent, prunePending, hasPending };
}
