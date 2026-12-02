// Admission hook: the only dispatch path for subagents (any agent).
// Validates the header, reserves a slot, prepares the worktree + brief,
// and rewrites the prompt with header + BOARD BLOCK + original body.
//
// No @opencode/plugin import. No direct ctx.session calls.

import path from "node:path";
import fs from "node:fs";
import { parseHeader } from "../ids.js";
import { canonicalBasis } from "../host/binding.js";
import { reviewWakeText } from "../gates/review-policy.js";
import { boardBlock, safeBriefRel, copyBrief, copyAbsoluteBrief } from "./brief.js";
import { extractSessionId, completedResult } from "./result.js";

const DEFAULTS = {
  worker_agent: "worker",
  admission_mode: "auto",
  root: null,
};

// config.root is the explicit override; the plugin resolves the real root from
// the session bind and passes it on the event. Never invent "main".
function resolveRoot(config, event) {
  const input = (event && event.input) || {};
  return config.root || (event && (event.root || event.boardRoot)) || input.root || null;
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

    const parsed = parse(typeof input.prompt === "string" ? input.prompt : "");
    // Subagent is always gated; any other tool only when its prompt opens with
    // a valid header, so a renamed dispatch tool still admits.
    const dispatch = event.tool === "subagent" || event.isDispatch === true || (parsed && parsed.ok);
    if (!dispatch) {
      return undefined;
    }
    if (!parsed || !parsed.ok) {
      return refusal((parsed && parsed.reason) || "missing or invalid header");
    }

    const root = resolveRoot(cfg, event);
    if (!root) return refusal("board root not resolved", "Call board_attach(root) in the main session first.");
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
    input.prompt = `${header}\n${boardBlock({
      root,
      taskId,
      worktreeId,
      worktreePath,
      briefPath,
      briefMissing,
      header,
      workspace,
    })}\n${parsed.rest || ""}`;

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

    return undefined;
  }

  async function afterTool(event) {
    if (!event) return undefined;
    const input = event.input || {};
    const parsed = parse(typeof input.prompt === "string" ? input.prompt : "");
    const dispatch = event.tool === "subagent" || event.isDispatch === true || (parsed && parsed.ok);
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

  return { beforeTool, afterTool };
}
