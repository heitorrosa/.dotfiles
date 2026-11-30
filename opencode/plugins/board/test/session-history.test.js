import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";

const ROOT = "swarm-session-history";

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-session-history-"));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const store = new BoardStore({ dir });
  const tasks = new TaskService({ store, config: { max_workers: 3 } });
  return { store, tasks };
}

test("fresh task starts with empty session history", async (t) => {
  const { tasks } = fixture(t);
  const task = await tasks.create(ROOT, { title: "history" });
  assert.deepEqual(task.session_ids, []);
});

test("bind A records A; release then bind B appends; re-bind A does not duplicate", async (t) => {
  const { tasks } = fixture(t);
  const created = await tasks.create(ROOT, { title: "history" });

  await tasks.admit(ROOT, created.header, ROOT);
  const boundA = await tasks.bindSession(ROOT, created.id, "ses-A");
  assert.deepEqual(boundA.session_ids, ["ses-A"]);
  assert.equal(boundA.session_id, "ses-A");

  const released = await tasks.release(ROOT, created.id);
  assert.equal(released.session_id, null);
  assert.deepEqual(released.session_ids, ["ses-A"], "release keeps history");

  await tasks.admit(ROOT, created.header, ROOT);
  const boundB = await tasks.bindSession(ROOT, created.id, "ses-B");
  assert.deepEqual(boundB.session_ids, ["ses-A", "ses-B"]);
  assert.equal(boundB.session_id, "ses-B", "session_id is the latest id");

  await tasks.admit(ROOT, created.header, ROOT);
  const reBoundA = await tasks.bindSession(ROOT, created.id, "ses-A");
  assert.deepEqual(reBoundA.session_ids, ["ses-A", "ses-B"], "no duplicate");
  assert.equal(reBoundA.session_id, "ses-A");
});

test("attach also records the session history", async (t) => {
  const { tasks } = fixture(t);
  const created = await tasks.create(ROOT, { title: "history" });

  const attached = await tasks.attach(ROOT, created.id, "ses-C");
  assert.deepEqual(attached.session_ids, ["ses-C"]);
  assert.equal(attached.session_id, "ses-C");
});
