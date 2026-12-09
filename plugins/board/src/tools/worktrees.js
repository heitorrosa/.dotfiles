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
      if (!id) return { content: errJson("`task_id` is required.") };
      if (!deps.tasks || typeof deps.tasks.removeWorktree !== "function")
        return { content: errJson("tasks.removeWorktree is unavailable.") };
      let res;
      try {
        res = await deps.tasks.removeWorktree(root, id, !!(args && args.force));
      } catch (e) {
        return { content: errJson(String((e && e.message) || e)) };
      }
      if (!res || res.ok === false) return { content: errJson((res && res.reason) || "worktree removal failed.") };
      return {
        content: okJson({ ok: true, task_id: id, removed: res.removed, task: taskPayload(res.task) }),
      };
    },
  };
}
