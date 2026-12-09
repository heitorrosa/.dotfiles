// Log paths must be resolvable from the environment so unit tests never append
// to the production board logs. Production keeps the same defaults.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { registerHooks } from "../src/hooks.js";
import {
  admissionLogPath,
  hookTraceLogPath,
  logPath,
  appendLog,
  DEFAULT_ADMISSION_LOG,
  DEFAULT_HOOK_TRACE_LOG,
  DEFAULT_LOG_DIR,
} from "../src/load-state.js";
import { loadConfig } from "../src/config.js";
import { BoardStore } from "../src/store.js";

class FakeToolError extends Error {}

const savedLogEnv = {
  BOARD_HOOK_TRACE_LOG: process.env.BOARD_HOOK_TRACE_LOG,
  BOARD_ADMISSION_LOG: process.env.BOARD_ADMISSION_LOG,
};
let logDir;

const readIfExists = (file) => (fs.existsSync(file) ? fs.readFileSync(file, "utf8") : null);

beforeEach(() => {
  logDir = fs.mkdtempSync(path.join(os.tmpdir(), "log-paths-"));
  process.env.BOARD_HOOK_TRACE_LOG = path.join(logDir, "hook-trace.log");
  process.env.BOARD_ADMISSION_LOG = path.join(logDir, "admission.log");
});
afterEach(() => {
  for (const [key, value] of Object.entries(savedLogEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  fs.rmSync(logDir, { recursive: true, force: true });
});

test("log paths: default to the production board logs", () => {
  delete process.env.BOARD_HOOK_TRACE_LOG;
  delete process.env.BOARD_ADMISSION_LOG;
  assert.equal(hookTraceLogPath(), DEFAULT_HOOK_TRACE_LOG);
  assert.equal(admissionLogPath(), DEFAULT_ADMISSION_LOG);
  assert.equal(DEFAULT_HOOK_TRACE_LOG, "C:/Users/Administrator/.local/share/opencode/board/hook-trace.log");
  assert.equal(DEFAULT_ADMISSION_LOG, "C:/Users/Administrator/.local/share/opencode/board/admission.log");
});

test("log paths: env overrides are used", () => {
  assert.equal(hookTraceLogPath(), path.join(logDir, "hook-trace.log"));
  assert.equal(admissionLogPath(), path.join(logDir, "admission.log"));
});

test("log paths: hooks write only to the env paths, never production", async () => {
  const childSid = "ses-logpath-" + process.pid + "-" + Date.now();
  const parentSid = "ses-logpath-parent";
  const hookFns = {};
  const fakeAdmission = {
    beforeTool: async () => undefined,
    afterTool: async () => undefined,
    takePendingForParent: () => null,
  };
  const store = new BoardStore({ dir: fs.mkdtempSync(path.join(os.tmpdir(), "log-paths-store-")) });
  const ctx = {
    tool: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
      },
    },
    session: {
      hook: async () => ({ dispose: async () => {} }),
      get: async ({ sessionID }) => (sessionID === childSid ? { parentID: parentSid } : {}),
    },
    event: { subscribe: async () => ({ dispose: async () => {} }) },
  };
  const deps = {
    config: { root: null },
    store,
    tasks: { list: () => [], get: () => null, bindSession: async () => {}, attach: async () => {} },
    liveness: { ingest() {}, seed() {}, snapshot: () => null, onSessionIdle: async () => {} },
    admission: fakeAdmission,
    reviewGate: { beforeTool: () => undefined, afterTool() {} },
    statusGate: { beforeTool: () => undefined, afterTool: () => false, dispose() {} },
    wake: async () => {},
    importAdmission: async () => ({ createAdmission: () => fakeAdmission }),
    log: () => {},
    rootsFromStore: () => [],
    resolveRootSync: (sid) => (sid === parentSid ? "root1" : null),
    toolError: FakeToolError,
  };

  await registerHooks(ctx, deps);
  await hookFns["execute.before"]({
    tool: "subagent",
    sessionID: childSid,
    input: { text: "[t-log;wt-log] go" },
  });

  const trace = fs.readFileSync(hookTraceLogPath(), "utf8");
  assert.match(trace, /"phase":"register"/);
  assert.ok(trace.includes(childSid), "the temp trace must record this test's dispatch");

  const admission = fs.readFileSync(admissionLogPath(), "utf8");
  assert.ok(admission.includes(childSid), "the temp admission log must record the inherited root");
  assert.match(admission, /root inherited from parent chain/);

  // Sibling test files run concurrently and may append their own lines to the
  // production logs, so assert only that this test's unique session never lands there.
  assert.ok(
    !(readIfExists(DEFAULT_HOOK_TRACE_LOG) || "").includes(childSid),
    "production trace must not record this test",
  );
  assert.ok(
    !(readIfExists(DEFAULT_ADMISSION_LOG) || "").includes(childSid),
    "production admission must not record this test",
  );
});

test("log paths: config log_dir overrides the default directory", () => {
  const config = loadConfig({ options: { log_dir: logDir } });
  assert.equal(config.log_dir, logDir);
  assert.equal(logPath("hook-trace.log", config), path.join(logDir, "hook-trace.log"));
});

test("log paths: default log_dir and max_log_bytes are unchanged when unset", () => {
  const config = loadConfig({});
  assert.equal(config.log_dir, DEFAULT_LOG_DIR);
  assert.equal(config.max_log_bytes, 1024 * 1024);
  assert.equal(loadConfig({ options: { max_log_bytes: "64" } }).max_log_bytes, 64);
});

test("log rotation: keeps one previous file and starts fresh", () => {
  const file = path.join(logDir, "rotate.log");
  fs.writeFileSync(file, "a".repeat(32));
  appendLog(file, "first\n", 32);
  assert.ok(fs.existsSync(file + ".1"), "oversized log must be renamed to .1");
  assert.equal(fs.readFileSync(file, "utf8"), "first\n");

  fs.writeFileSync(file, "b".repeat(32));
  appendLog(file, "second\n", 32);
  assert.match(fs.readFileSync(file + ".1", "utf8"), /^b/, "older .1 is replaced");
  assert.equal(fs.readFileSync(file, "utf8"), "second\n");
});

test("log append: an unwritable path never throws", () => {
  const asFile = path.join(logDir, "not-a-dir");
  fs.writeFileSync(asFile, "x");
  assert.doesNotThrow(() => appendLog(path.join(asFile, "nested.log"), "boom\n", 1024));
});
