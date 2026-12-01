import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";

const ROOT = "swarm-tasks-attach";

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-tasks-attach-"));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: { max_workers: 3 } });
  return { store, tasks };
}

test("attach for the already-bound session sets attached", async (t) => {
  const { tasks } = fixture(t);
  const created = await tasks.create(ROOT, { title: "attach-same" });

  await tasks.admit(ROOT, created.header, ROOT);
  const bound = await tasks.bindSession(ROOT, created.id, "ses-same");
  assert.equal(bound.attached, false, "bindSession alone does not attach");

  const attached = await tasks.attach(ROOT, created.id, "ses-same");
  assert.equal(attached.attached, true, "same-session attach marks attached");
  assert.equal(attached.session_id, "ses-same");
});
