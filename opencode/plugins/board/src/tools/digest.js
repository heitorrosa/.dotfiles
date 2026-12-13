// board_digest tool.
import { resolveRoot } from "./context.js";
import { countBy } from "./render.js";
import { stallEntries } from "../digest.js";

export function boardDigestTool(deps, config) {
  return {
    name: "board_digest",
    description: "Ready queue, running tasks, free slots and stall flags for this board.",
    input: { type: "object", properties: {}, additionalProperties: false },
    async execute(_args, context) {
      const sessionID = (context && context.sessionID) || "";
      const root = await resolveRoot(deps.ctx, sessionID, deps.store);
      const list = deps.tasks.list(root, {});
      const byStatus = countBy(list, "status");
      const running = list.filter((t) => t.status === "dispatching" || t.status === "running");
      const ready = list.filter((t) => t.status === "ready");
      const stalls = stallEntries(list);
      const perCaller = Number.isFinite(Number(config.max_workers))
        ? Math.max(0, Math.floor(Number(config.max_workers)))
        : 5;
      const me = sessionID ? String(sessionID) : null;
      const mine = running.filter(
        (t) => (t.dispatched_by == null ? null : String(t.dispatched_by)) === me,
      ).length;
      const lines = [
        "BOARD ROOT: " + root,
        "ready: " + (ready.length ? ready.map((t) => t.id).join(", ") : "(none)"),
        "running: " + (running.length ? running.map((t) => t.id + ":" + t.status).join(", ") : "(none)"),
        "mine: " + mine + "/" + perCaller + " (caller " + (me || "?") + ")",
        "total: " + running.length + " running",
        "free slots: " + Math.max(0, perCaller - mine) + "/" + perCaller + " (caller " + (me || "?") + ")",
        "stalled: " + (stalls.length ? stalls.map((s) => s.task_id).join(", ") : "(none)"),
        "queue: " + (byStatus.queued || 0) + "  running: " + running.length + "  review: " + (byStatus.review || 0),
      ];
      return { content: lines.join("\n"), stalls };
    },
  };
}
