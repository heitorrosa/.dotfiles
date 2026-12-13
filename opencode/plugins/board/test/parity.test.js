// Parity guards: the refactored fork must match the live v2 board surface.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadConfig } from "../src/config.js";
import { registerTools } from "../src/tools.js";
import * as barrel from "../src/tools.js";
import { registerHooks } from "../src/hooks.js";

// Keep this file's logging in a temp dir, never the production board logs.
const savedLogEnv = {
  BOARD_HOOK_TRACE_LOG: process.env.BOARD_HOOK_TRACE_LOG,
  BOARD_ADMISSION_LOG: process.env.BOARD_ADMISSION_LOG,
};
let logDir;
beforeEach(() => {
  logDir = fs.mkdtempSync(path.join(os.tmpdir(), "parity-logs-"));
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

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const SRC = path.join(ROOT, "src");

const EXPECTED_TOOLS = [
  "board_attach",
  "board_post",
  "board_read",
  "board_reset",
  "board_task_create",
  "board_task_claim",
  "board_task_attach",
  "board_task_list",
  "board_task_metrics",
  "board_task_resume",
  "board_task_cancel",
  "board_worktree_remove",
  "board_merge",
  "board_verdict",
  "board_digest",
];

function srcFiles() {
  const out = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name.endsWith(".js")) out.push(full);
    }
  };
  walk(SRC);
  return out;
}

test("parity: registerTools yields the 15 tool names in order", () => {
  const names = [];
  const editor = { add: (tool) => names.push(tool.name) };
  const deps = {
    store: {},
    tasks: {},
    config: {},
    admission: {},
    liveness: {},
    metrics: {},
    digest: {},
  };
  registerTools(editor, deps);
  assert.deepEqual(names, EXPECTED_TOOLS);
  assert.equal(names.length, 15);
});

test("parity: loadConfig({}) matches config.json plus only board_dir", () => {
  const json = JSON.parse(fs.readFileSync(path.join(ROOT, "config.json"), "utf8"));
  const effective = loadConfig({});
  const jsonKeys = Object.keys(json);
  for (const key of jsonKeys) {
    assert.ok(key in effective, `effective config missing baseline key ${key}`);
    assert.equal(effective[key], json[key], `config value drift for ${key}`);
  }
  const extras = Object.keys(effective).filter((k) => !jsonKeys.includes(k));
  assert.deepEqual(extras, ["log_dir", "max_log_bytes", "board_dir"]);
});

test("parity: live and fork config.json share the same key set", () => {
  const livePath = "C:/Users/Administrator/.config/opencode/plugins/board/config.json";
  const ourJson = JSON.parse(fs.readFileSync(path.join(ROOT, "config.json"), "utf8"));
  const liveJson = JSON.parse(fs.readFileSync(livePath, "utf8"));
  // Values may be locally overridden in the live install; only the key set must match.
  assert.deepEqual(Object.keys(liveJson).sort(), Object.keys(ourJson).sort());
});

test("parity: no relative import cycle under src/", () => {
  const files = srcFiles();
  const graph = new Map();
  for (const file of files) {
    const code = fs.readFileSync(file, "utf8");
    const deps = [];
    for (const m of code.matchAll(/(?:import|export)[\s\S]*?from\s+["'](\.[^"']+)["']|import\s+["'](\.[^"']+)["']/g)) {
      const spec = m[1] || m[2];
      deps.push(path.resolve(path.dirname(file), spec));
    }
    graph.set(path.resolve(file), deps);
  }
  const state = new Map(); // 1 = visiting, 2 = done
  const stack = [];
  const visit = (node) => {
    const st = state.get(node);
    if (st === 2) return;
    assert.notEqual(st, 1, `import cycle: ${[...stack, node].join(" -> ")}`);
    state.set(node, 1);
    stack.push(node);
    for (const dep of graph.get(node) || []) {
      if (graph.has(dep)) visit(dep);
    }
    stack.pop();
    state.set(node, 2);
  };
  for (const file of graph.keys()) visit(file);
  assert.ok(graph.size >= 20, "expected to scan every src file");
});

test("parity: only src/index.js imports @opencode/plugin", () => {
  const offenders = [];
  for (const file of srcFiles()) {
    const rel = path.relative(ROOT, file).replaceAll("\\", "/");
    const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);
    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith("//")) continue;
      if (/from\s+["']@opencode\/plugin|import\(\s*["']@opencode\/plugin/.test(line)) {
        offenders.push(rel);
        break;
      }
    }
  }
  assert.deepEqual(offenders, ["src/index.js"]);
});

test("parity: src/tools.js barrel keeps all 11 public exports", () => {
  assert.deepEqual(Object.keys(barrel).sort(), [
    "autoAttachSession",
    "canonicalBasis",
    "headerFor",
    "parseHeader",
    "registerTools",
    "resetRootCache",
    "resolveRoot",
    "resolveRootSync",
    "sanitize",
    "worktreeIdFor",
    "worktreePermissions",
  ]);
});

function harness() {
  const calls = [];
  const hookFns = {};
  const ctx = {
    tool: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
      },
    },
    session: {
      hook: async (name, fn) => {
        hookFns[name] = fn;
        return { dispose: async () => {} };
      },
    },
    event: { subscribe: async function* () {} },
  };
  const deps = {
    config: { root: "root1" },
    store: {},
    tasks: { list: () => [{ id: "t1", session_id: "ses_1" }], get: () => null },
    liveness: {
      ingest() {},
      seed() {
        calls.push("seed");
      },
      snapshot: () => null,
      onSessionIdle: async () => {},
    },
    admission: {
      beforeTool: async () => {
        calls.push("admission");
      },
      afterTool: async () => {
        calls.push("admission-after");
        return { sessionId: "ses_2", root: "root1", taskId: "t1", status: "completed" };
      },
    },
    reviewGate: {
      beforeTool: () => {
        calls.push("review");
      },
      afterTool: () => {
        calls.push("review-after");
      },
    },
    statusGate: {
      beforeTool: () => {
        calls.push("status");
      },
      afterTool: () => {
        calls.push("status-after");
        return false;
      },
    },
    wake: async () => {},
    importAdmission: async () => {
      throw new Error("admission reload disabled in tests");
    },
    log: () => {},
    rootsFromStore: () => [],
    resolveRootSync: () => "root1",
    toolError: class FakeToolError extends Error {},
  };
  return { ctx, deps, calls, hookFns };
}

test("parity: hook order is review -> attach -> admission -> status", async () => {
  const { ctx, deps, calls, hookFns } = harness();
  await registerHooks(ctx, deps);

  await hookFns["execute.before"]({ tool: "subagent", sessionID: "ses_1", input: {} });
  assert.deepEqual(calls, ["review", "admission", "status"]);

  calls.length = 0;
  await hookFns["execute.after"]({
    tool: "subagent",
    status: "completed",
    sessionID: "ses_1",
    result: { content: "" },
  });
  assert.deepEqual(calls, ["review-after", "admission-after", "seed", "status-after"]);

  // The auto-attach step sits between the review gate and admission.
  const src = fs.readFileSync(path.join(SRC, "hooks.js"), "utf8");
  const pos = (needle) => {
    const i = src.indexOf(needle);
    assert.notEqual(i, -1, `hook marker missing: ${needle}`);
    return i;
  };
  assert.ok(pos("reviewGate.beforeTool(event") < pos("await autoAttachSession("));
  assert.ok(pos("await autoAttachSession(") < pos("admission.beforeTool({ ...event, root })"));
  assert.ok(pos("admission.beforeTool({ ...event, root })") < pos("statusGate.beforeTool(event, statusTask)"));
});
