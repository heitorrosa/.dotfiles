import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  headerFor,
  parseHeader,
  sanitize,
  taskId,
  worktreeIdFor,
} from "../src/ids.js";
import { BoardStore } from "../src/store.js";

function tmpdir(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "swarm-store-"));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });
  return dir;
}

test("header and ids roundtrip", () => {
  const id = taskId(1700000000000, () => 0.5);
  assert.match(id, /^t-[0-9a-z]+-[0-9a-f]{4}$/);
  assert.equal(id, `t-${(1700000000000).toString(36)}-8000`);

  const wid = worktreeIdFor(id);
  assert.equal(wid, `wt-${id}`);
  const header = headerFor(id, wid);
  assert.equal(header, `[${id};${wid}]`);

  const parsed = parseHeader(header);
  assert.deepEqual(parsed, { ok: true, taskId: id, worktreeId: wid, rest: "" });

  const body = parseHeader(`\n  ${header}  \nline one\nline two`);
  assert.equal(body.ok, true);
  assert.equal(body.taskId, id);
  assert.equal(body.worktreeId, wid);
  assert.equal(body.rest, "line one\nline two");

  assert.equal(parseHeader("[bad id;wt-x]").ok, false);
  assert.equal(parseHeader("[t-1;]").ok, false);
  assert.equal(parseHeader("no header here").ok, false);
  assert.equal(parseHeader("").ok, false);

  assert.equal(sanitize("swarm/build x"), "swarmbuildx");
  assert.equal(sanitize(""), "default");
  assert.equal(sanitize("abc", 2), "ab");
});

test("board read/write is atomic and roundtrips", (t) => {
  const dir = tmpdir(t);
  const store = new BoardStore({ dir });
  const root = "swarm-build";
  assert.equal(store.boardPath(root), path.join(dir, `${root}.json`));
  assert.equal(store.tasksPath(root), path.join(dir, `${root}.tasks.json`));
  assert.equal(store.metricsDir(root), path.join(dir, `${root}.metrics`));
  assert.equal(
    store.forksPath(),
    path.join(dir, "..", "sessions", "forks.json"),
  );

  const blank = store.readBoard(root);
  assert.deepEqual(blank, {
    root,
    next_seq: 1,
    messages: [],
    participants: [],
    dedupe: {},
  });

  const board = {
    root,
    next_seq: 3,
    messages: [
      {
        id: "msg-1",
        seq: 1,
        from: "main",
        to: "ALL",
        type: "INFO",
        body: "hello",
        reply_to: null,
        ts: 123,
        task_id: "t-1",
      },
    ],
    participants: ["main"],
    dedupe: { "ses|msg-1|hash": "msg-1" },
  };
  store.writeBoard(root, board);
  assert.deepEqual(store.readBoard(root), board);
  const leftovers = fs
    .readdirSync(dir)
    .filter((name) => name.endsWith(".tmp"));
  assert.deepEqual(leftovers, []);
});

test("task state defaults, order and json helpers", (t) => {
  const dir = tmpdir(t);
  const store = new BoardStore({ dir });
  const root = "r1";
  assert.deepEqual(store.readTasks(root), {
    root,
    next_seq: 1,
    tasks: {},
    order: [],
  });

  store.writeTasks(root, {
    root,
    next_seq: 2,
    next_task: 2,
    tasks: { "t-1": { id: "t-1", status: "ready" } },
    order: ["t-1"],
  });
  const read = store.readTasks(root);
  assert.equal(read.tasks["t-1"].status, "ready");
  assert.deepEqual(read.order, ["t-1"]);

  assert.deepEqual(store.readJson(path.join(dir, "missing.json"), { a: 1 }), {
    a: 1,
  });
  store.writeJsonAtomic(path.join(dir, "nested", "v.json"), { ok: true });
  assert.deepEqual(store.readJson(path.join(dir, "nested", "v.json")), {
    ok: true,
  });

  const log = path.join(dir, "log.jsonl");
  store.appendLine(log, { n: 1 });
  store.appendLine(log, { n: 2 });
  const lines = store.readText(log, "").trim().split("\n").map(JSON.parse);
  assert.deepEqual(lines, [{ n: 1 }, { n: 2 }]);
  assert.equal(store.readText(path.join(dir, "nope.txt"), "fallback"), "fallback");
});

test("withLock serializes callers and returns fn result", async (t) => {
  const dir = tmpdir(t);
  const store = new BoardStore({ dir });
  const root = "locked";
  const events = [];
  let inside = 0;
  let maxInside = 0;
  let counter = 0;

  const work = async (n) => {
    return store.withLock(root, async () => {
      inside += 1;
      maxInside = Math.max(maxInside, inside);
      events.push(`start-${n}`);
      await new Promise((resolve) => setTimeout(resolve, 5));
      counter += 1;
      events.push(`end-${n}`);
      inside -= 1;
      return n * 2;
    });
  };

  const results = await Promise.all([work(1), work(2), work(3), work(4), work(5)]);
  assert.deepEqual(results, [2, 4, 6, 8, 10]);
  assert.equal(counter, 5);
  assert.equal(maxInside, 1);
  assert.equal(events.length, 10);
  assert.equal(store.lockPath(root) && fs.existsSync(store.lockPath(root)), false);
});

test("withLock takes over a stale lock directory", async (t) => {
  const dir = tmpdir(t);
  const store = new BoardStore({ dir });
  const root = "stale";
  const lock = store.lockPath(root);
  fs.mkdirSync(lock, { recursive: true });
  const old = new Date(Date.now() - 60_000);
  fs.utimesSync(lock, old, old);

  const value = await store.withLock(root, async () => "taken-over");
  assert.equal(value, "taken-over");
  assert.equal(fs.existsSync(lock), false);
});
