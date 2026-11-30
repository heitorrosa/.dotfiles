// board_task_metrics tool.
import { ctxBoard } from "./context.js";
import {
  errJson,
  fallbackBoardMetrics,
  metricsApi,
  okJson,
  renderTable,
} from "./render.js";

export function taskMetricsTool(deps, config) {
  return {
    name: "board_task_metrics",
    description: "Counters, tokens, cost and stall state for one task or the whole board.",
    input: {
      type: "object",
      properties: {
        task_id: { type: "string", description: "Optional single task id" },
        format: { type: "string", enum: ["table", "json"], description: "Output format (default json)" },
      },
      additionalProperties: false,
    },
    async execute(args, context) {
      const { root } = await ctxBoard(deps, context);
      if (args && args.task_id) {
        const id = String(args.task_id);
        const task = deps.tasks.get(root, id);
        if (!task) return { content: errJson("Unknown task '" + id + "'.") };
        const m = typeof deps.tasks.metrics === "function" ? deps.tasks.metrics(root, id) : metricsApi(deps).taskMetrics(task);
        if ((args.format || "json") === "table") return { content: renderTable([m || {}]) };
        return { content: okJson({ task_id: id, metrics: m || {} }) };
      }
      const list = deps.tasks.list(root, {});
      const board = metricsApi(deps).boardMetrics ? metricsApi(deps).boardMetrics(list) : fallbackBoardMetrics(list, config);
      const perTask = list.map((t) => ({
        id: t.id,
        status: t.status,
        agent: t.agent,
        attempts: t.attempts || 0,
        ...(typeof deps.tasks.metrics === "function" ? { metrics: deps.tasks.metrics(root, t.id) } : {}),
      }));
      if ((args && args.format) === "table")
        return { content: renderTable(perTask, ["id", "status", "agent", "attempts"]) };
      return { content: okJson({ root, board, tasks: perTask }) };
    },
  };
}
