// Focused unit tests for the two sessions integration defects:
//   12. Windows CLI fork spawn (.exe vs .cmd shim)
//   13. fork hook input shape (new id only) -> alias + task pointer, once
// No real opencode process is spawned; spawnFn and ctx are fakes.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { EventEmitter } from "node:events";

import {
  setupSessions,
  forkEventIds,
  forkViaCli,
  forkArgs,
  resolveCliCommand,
} from "../index.js";

const COMSPEC = process.env.ComSpec || "cmd.exe";

function tmpDir(label) {
  return fs.mkdtempSync(path.join(os.tmpdir(), `${label}-`));
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(value), "utf8");
}

function fakeChild(payload) {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  child.kill = () => {};
  setImmediate(() => {
    if (payload) child.stdout.emit("data", payload);
    child.emit("close", 0);
  });
  return child;
}

// ── defect 12: executable resolution ───────────────────────────────────────

test("resolveCliCommand runs a .cmd shim through cmd.exe with the path quoted apart", () => {
  const cmdPath = "C:\\Users\\x\\AppData\\Roaming\\npm\\opencode.cmd";
  const r = resolveCliCommand(cmdPath, "win32");
  assert.equal(r.file, COMSPEC);
  assert.deepEqual(r.prefix, ["/c", cmdPath]);
  assert.equal(r.via, "cmd");
});

test("resolveCliCommand runs a .exe directly and never through a shell", () => {
  const r = resolveCliCommand("C:\\tools\\opencode.exe", "win32");
  assert.deepEqual(r, { file: "C:\\tools\\opencode.exe", prefix: [], via: "direct" });
  assert.deepEqual(resolveCliCommand(undefined, "linux"), { file: "opencode", prefix: [], via: "direct" });
});

test("forkViaCli spawns cmd.exe /c with separate argv on Windows", async () => {
  const calls = [];
  const spawnFn = (file, args, opts) => {
    calls.push({ file, args, opts });
    return fakeChild(JSON.stringify({ data: { id: "ses_cli_fork" } }));
  };
  const cmdPath = "C:\\npm\\opencode.cmd";
  const id = await forkViaCli("ses_src", "msg-9", { spawnFn, cli: cmdPath, platform: "win32" });
  assert.equal(id, "ses_cli_fork");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].file, COMSPEC);
  assert.equal(calls[0].args[0], "/c");
  assert.equal(calls[0].args[1], cmdPath);
  assert.deepEqual(calls[0].args.slice(2), forkArgs("ses_src", "msg-9"));
  assert.equal(calls[0].opts.shell, false);
});

// ── defect 13: hook input shape ────────────────────────────────────────────

test("forkEventIds treats sessionID as the new id and reads the parent for the source", async () => {
  const ctx = {
    session: {
      async get({ sessionID }) {
        assert.equal(sessionID, "ses_new");
        return { id: "ses_new", parentID: "ses_src" };
      },
    },
  };
  assert.deepEqual(await forkEventIds(ctx, { sessionID: "ses_new" }), {
    sourceID: "ses_src",
    newID: "ses_new",
  });
  // explicit source field wins, no lookup needed
  assert.deepEqual(
    await forkEventIds({ session: {} }, { sessionID: "ses_new", parentID: "ses_src" }),
    { sourceID: "ses_src", newID: "ses_new" },
  );
  // unknown parent -> skip, never guess
  assert.deepEqual(
    await forkEventIds({ session: { async get() { return null; } } }, { sessionID: "ses_new" }),
    { sourceID: null, newID: "ses_new" },
  );
  // self-loop is not a fork
  assert.deepEqual(
    await forkEventIds({ session: {} }, { sessionID: "ses_x", parentID: "ses_x" }),
    { sourceID: null, newID: "ses_x" },
  );
});

test("one fork event updates the alias map and task session pointer exactly once", async () => {
  const boardDir = tmpDir("forkcontract");
  const source = "ses_src";
  const newID = "ses_new";
  const root = "swarm-build";
  writeJson(path.join(boardDir, "bind.json"), { [source]: root });
  writeJson(path.join(boardDir, "bind-ts.json"), { [source]: 1000 });
  writeJson(path.join(boardDir, `${root}.json`), {
    root, next_seq: 1, messages: [], participants: [], dedupe: {},
  });
  writeJson(path.join(boardDir, `${root}.tasks.json`), {
    root,
    next_task: 2,
    tasks: {
      "t-1": { id: "t-1", status: "running", session_id: source },
      "t-2": { id: "t-2", status: "queued", session_id: null },
    },
    order: ["t-1", "t-2"],
  });

  const hooks = new Map();
  const ctx = {
    storage: undefined,
    session: {
      async get({ sessionID }) {
        return sessionID === newID ? { id: newID, parentID: source } : null;
      },
      async hook(name, fn) {
        hooks.set(name, fn);
        return () => hooks.delete(name);
      },
    },
    tool: { async transform(fn) { fn({ add() {} }); } },
  };

  const plugin = await setupSessions(ctx, {
    boardDir,
    forksPath: path.join(tmpDir("forkptr"), "forks.json"),
  });

  const onFork = hooks.get("fork");
  assert.equal(typeof onFork, "function");

  await onFork({ sessionID: newID });
  await onFork({ sessionID: newID });

  // alias map: forward and reverse point at the pair
  assert.equal((await plugin.pointers.resolve(source)).sessionID, newID);
  assert.equal((await plugin.pointers.resolve(newID)).sessionID, newID);

  const bind = readJson(path.join(boardDir, "bind.json"));
  assert.equal(bind[newID], root);

  const tasks = readJson(path.join(boardDir, `${root}.tasks.json`));
  assert.equal(tasks.tasks["t-1"].session_id, newID);
  assert.deepEqual(tasks.tasks["t-1"].previous_session_ids, [source]);
  assert.equal(tasks.tasks["t-2"].session_id, null);

  // no double rebind: one INFO post, one alias hop
  const board = readJson(path.join(boardDir, `${root}.json`));
  assert.equal(board.messages.length, 1);
  assert.equal(board.messages[0].from, newID);

  await plugin.cleanup();
  assert.equal(hooks.has("fork"), false);
});
