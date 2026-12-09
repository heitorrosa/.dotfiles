// Tool surface entry point: registration order and the per-sender post bucket.
import {
  boardAttachTool,
  boardPostTool,
  boardReadTool,
  boardResetTool,
} from "./board.js";
import {
  taskAttachTool,
  taskCancelTool,
  taskClaimTool,
  taskCreateTool,
  taskListTool,
  taskResumeTool,
  taskVerdictTool,
} from "./tasks.js";
import { taskMetricsTool } from "./metrics.js";
import { boardMergeTool, worktreeRemoveTool } from "./worktrees.js";
import { boardDigestTool } from "./digest.js";

/**
 * Register every board tool on the supplied editor.
 * deps = { ctx, store, tasks, config, admission, liveness, metrics, digest }
 */
export function registerTools(editor, deps) {
  if (!editor || typeof editor.add !== "function")
    throw new Error("registerTools: editor.add is required");
  if (!deps || !deps.store || !deps.tasks) throw new Error("registerTools: store and tasks are required");
  const config = deps.config || {};

  // Per-sender token bucket for board_post. Burst is the capacity and
  // rate_limit_per_min is the refill rate; 0/absent disables the check.
  const rateLimitPerMin = Number(config.rate_limit_per_min ?? 6);
  const rateLimitBurst = Number(config.rate_limit_burst ?? 3);
  const postBuckets = new Map();

  function rateLimited(sender) {
    if (!(rateLimitPerMin > 0)) return false;
    const capacity = rateLimitBurst > 0 ? rateLimitBurst : 1;
    const now = Date.now();
    let bucket = postBuckets.get(sender);
    if (!bucket) {
      bucket = { tokens: capacity, at: now };
      postBuckets.set(sender, bucket);
    }
    bucket.tokens = Math.min(capacity, bucket.tokens + ((now - bucket.at) / 60_000) * rateLimitPerMin);
    bucket.at = now;
    if (bucket.tokens < 1) return true;
    bucket.tokens -= 1;
    return false;
  }

  // ── legacy four ───────────────────────────────────────────────────────────
  editor.add(boardAttachTool(deps));
  editor.add(boardPostTool(deps, rateLimited));
  editor.add(boardReadTool(deps));
  editor.add(boardResetTool(deps));

  // ── task tools ────────────────────────────────────────────────────────────
  editor.add(taskCreateTool(deps, config));
  editor.add(taskClaimTool(deps));
  editor.add(taskAttachTool(deps));
  editor.add(taskListTool(deps));
  editor.add(taskMetricsTool(deps, config));
  editor.add(taskResumeTool(deps));
  editor.add(taskCancelTool(deps));
  editor.add(worktreeRemoveTool(deps));
  editor.add(boardMergeTool(deps));
  editor.add(taskVerdictTool(deps));
  editor.add(boardDigestTool(deps, config));
}
