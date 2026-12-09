// Item 11: board_digest exposes stall flags as structured data, not text only.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { TaskService } from "../src/tasks/index.js";
import { BoardStore } from "../src/store.js";
import { registerTools } from "../src/tools.js";

function setup() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-stalls-"));
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: {} });
  return { store, tasks, root: "root1" };
}

test("board_digest returns a structured stalls array for a forced stall", async () => {
  const { store, tasks, root } = setup();
  store.writeBind({ ses_a: root });
  const task = await tasks.create(root, { title: "stalled one" });
  await tasks.transition(root, task.id, "stalled", {
    stall_kind: "no_result",
    stalled_at: Date.now() - 5000,
  });

  const tools = new Map();
  registerTools(
    { add: (def) => tools.set(def.name, def) },
    { ctx: { session: { get: async () => ({}) } }, store, tasks, config: {} },
  );

  const digest = await tools.get("board_digest").execute({}, { sessionID: "ses_a" });
  assert.match(digest.content, new RegExp(task.id));
  assert.equal(digest.stalls.length, 1);
  assert.equal(digest.stalls[0].task_id, task.id);
  assert.equal(digest.stalls[0].flag, "no_result");
  assert.ok(digest.stalls[0].age_ms >= 5000);
});
