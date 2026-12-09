// Worktree removal and merge tools.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { ctxBoard, resolveRoot } from "./context.js";
import { errJson, okJson, taskPayload } from "./render.js";

const run = promisify(execFile);

async function git(cwd, args) {
  return run("git", ["-C", cwd, ...args], {
    shell: false,
    windowsHide: true,
    maxBuffer: 32 * 1024 * 1024,
  });
}

function out(result) {
  return String((result && result.stdout) || "").trim();
}

// MergeConflict carries the paths a merge could not reconcile so the tool can
// name them and leave the target untouched.
class MergeConflict extends Error {
  constructor(paths) {
    super("merge conflict");
    this.paths = paths;
  }
}

async function mergeInto(task, target) {
  const wt = task.worktree;
  const head = out(await git(wt.path, ["rev-parse", "HEAD"]));
  if (!head) throw new Error("task worktree has no HEAD commit");

  let shared = false;
  try {
    shared = Boolean(out(await git(target, ["merge-base", "HEAD", head])));
  } catch {
    shared = false;
  }

  if (shared) {
    try {
      await git(target, ["merge", "--no-ff", "-m", `board: merge ${task.id}`, head]);
    } catch (e) {
      let conflicts = "";
      try {
        conflicts = out(await git(target, ["diff", "--name-only", "--diff-filter=U"]));
      } catch {
        /* best effort */
      }
      try {
        await git(target, ["merge", "--abort"]);
      } catch {
        /* best effort */
      }
      const paths = conflicts.split(/\r?\n/).filter(Boolean);
      throw new MergeConflict(paths.length ? paths : ["(unknown)"]);
    }
  } else {
    // Shadow worktrees live in a separate object store, so the committed
    // change travels as a patch: base..HEAD applied onto the target.
    const base = wt.base && wt.base !== "HEAD" ? wt.base : `${head}^`;
    const patch = String((await git(wt.path, ["diff", base, head])).stdout || "");
    if (!patch.trim()) throw new Error("task worktree has no committed change");
    const patchPath = path.join(os.tmpdir(), `board-merge-${process.pid}-${Date.now()}.patch`);
    fs.writeFileSync(patchPath, patch);
    try {
      try {
        await git(target, ["apply", "--check", "--3way", patchPath]);
      } catch (e) {
        const msg = String((e && (e.stderr || e.stdout || e.message)) || "");
        const paths = [...msg.matchAll(/(?:patch failed:|error:)\s*([^\s:]+)(?::\d+)?(?:: patch does not apply)?/g)]
          .map((m) => m[1])
          .filter((p) => p && p !== "patch" && !p.startsWith("error"));
        throw new MergeConflict(paths.length ? [...new Set(paths)] : ["(unknown)"]);
      }
      await git(target, ["apply", "--3way", patchPath]);
      await git(target, ["add", "-A"]);
      await git(target, ["commit", "-m", `board: merge ${task.id}`]);
    } finally {
      try {
        fs.unlinkSync(patchPath);
      } catch {
        /* best effort */
      }
    }
  }

  return out(await git(target, ["rev-parse", "HEAD"]));
}

export function boardMergeTool(deps) {
  return {
    name: "board_merge",
    description:
      "Main only: merge a done task's committed worktree change into a target checkout. Aborts on conflict and leaves the target untouched.",
    input: {
      type: "object",
      properties: {
        task_id: { type: "string", description: "Task id" },
        target: { type: "string", description: "Target checkout to merge into (defaults to the canonical dir)" },
      },
      required: ["task_id"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const sessionID = (context && context.sessionID) || "";
      const root = await resolveRoot(deps.ctx, sessionID, deps.store);
      if (!deps.store.isCallerAuthorized(root, sessionID))
        return { content: errJson("Only the root ('main') session can merge tasks. Call board_read first.") };
      const id = String((args && args.task_id) || "").trim();
      if (!id) return { content: errJson("`task_id` is required.") };
      const task = deps.tasks.get(root, id);
      if (!task) return { content: errJson("Unknown task '" + id + "'.") };
      if (task.status !== "done")
        return { content: errJson("Task '" + id + "' is " + task.status + "; merge only applies to done tasks.") };
      const wt = task.worktree;
      if (!wt || !wt.path || wt.removed)
        return { content: errJson("Task '" + id + "' has no worktree to merge.") };

      const config = deps.config || {};
      const target = path.resolve(
        String((args && args.target) || config.canonical_dir || config.checkout || process.cwd()),
      );

      let status;
      try {
        status = out(await git(target, ["status", "--porcelain"]));
      } catch (e) {
        return { content: errJson("Target '" + target + "' is not a git checkout: " + String((e && e.message) || e)) };
      }
      if (status)
        return { content: errJson("Target '" + target + "' has uncommitted changes; commit or stash them first.") };

      try {
        const head = await mergeInto(task, target);
        return { content: okJson({ ok: true, task_id: id, target, head, task: taskPayload(task) }) };
      } catch (e) {
        if (e instanceof MergeConflict)
          return { content: errJson("Merge conflict in: " + e.paths.join(", ") + "; target left untouched.") };
        return { content: errJson("Merge failed: " + String((e && e.message) || e)) };
      }
    },
  };
}

export function worktreeRemoveTool(deps) {
  return {
    name: "board_worktree_remove",
    description: "Explicit cleanup: remove a task's worktree. Use force for uncommitted changes.",
    input: {
      type: "object",
      properties: {
        task_id: { type: "string", description: "Task id" },
        force: { type: "boolean", description: "Discard modified/untracked files" },
      },
      required: ["task_id"],
      additionalProperties: false,
    },
    async execute(args, context) {
      const { root } = await ctxBoard(deps, context);
      const id = String((args && args.task_id) || "").trim();
      const task = deps.tasks.get(root, id);
      if (!task) return { content: errJson("Unknown task '" + id + "'.") };
      const wt = task.worktree;
      if (!wt || !wt.path) return { content: errJson("Task '" + id + "' has no worktree to remove.") };
      if (!deps.worktrees || typeof deps.worktrees.remove !== "function")
        return { content: errJson("worktrees.remove is unavailable.") };
      await deps.worktrees.remove(wt.path, !!(args && args.force));
      const next = await deps.tasks.transition(root, id, task.status, {
        worktree: { ...wt, removed: true, owned: false },
      });
      return { content: okJson({ ok: true, task_id: id, removed: wt.path, task: taskPayload(next) }) };
    },
  };
}
