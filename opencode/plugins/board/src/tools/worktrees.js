// Worktree removal tool.
import { ctxBoard } from "./context.js";
import { errJson, okJson, taskPayload } from "./render.js";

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
