// Hook registration semantics: one before/after pair per registerHooks call,
// disposers are per-pair, dispatch headers reach admission, and admission
// failures must fail closed.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { registerHooks } from "../src/hooks.js";

// Keep this file's logging in a temp dir, never the production board logs.
const savedLogEnv = {
  BOARD_HOOK_TRACE_LOG: process.env.BOARD_HOOK_TRACE_LOG,
  BOARD_ADMISSION_LOG: process.env.BOARD_ADMISSION_LOG,
};
let logDir;
beforeEach(() => {
  delete globalThis.__BOARD_HOOKS_REGISTRY__;
  logDir = fs.mkdtempSync(path.join(os.tmpdir(), "hook-reg-logs-"));
  process.env.BOARD_HOOK_TRACE_LOG = path.join(logDir, "hook-trace.log");
  process.env.BOARD_ADMISSION_LOG = path.join(logDir, "admission.log");
});
afterEach(() => {
  delete globalThis.__BOARD_HOOKS_REGISTRY__;
  for (const [key, value] of Object.entries(savedLogEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  fs.rmSync(logDir, { recursive: true, force: true });
});

// Fake ctx.tool.hook that keeps a real registry: each registration is stored
// and its disposer removes only that entry.
function fakeCtx() {
  const registry = {};
  const add = (name) => async (fn) => {
    if (!registry[name]) registry[name] = [];
    const entry = { fn };
    registry[name].push(entry);
    return {
      dispose: async () => {
        const list = registry[name];
        if (!list) return;
        const i = list.indexOf(entry);
        if (i >= 0) list.splice(i, 1);
      },
    };
  };
  const ctx = {
    tool: { hook: (name, fn) => add(name)(fn) },
    session: { hook: (name, fn) => add(name)(fn) },
    event: {
      subscribe: async function* () {
        // no events; subscription ends immediately
      },
    },
  };
  return { ctx, registry };
}

function fakeDeps(admission) {
  return {
    config: { root: "root1" },
    store: {},
    tasks: { list: () => [], get: () => null },
    liveness: { ingest() {}, seed() {}, snapshot: () => null, onSessionIdle: async () => {} },
    admission,
    reviewGate: { beforeTool: () => undefined, afterTool() {} },
    statusGate: { beforeTool: () => undefined, afterTool: () => false, dispose() {} },
    wake: async () => {},
    // Pin the injected admission; the reload path is irrelevant here.
    importAdmission: async () => {
      throw new Error("admission reload disabled in tests");
    },
    log: () => {},
    resolveRootSync: () => "root1",
  };
}

const passingAdmission = () => ({ beforeTool: async () => undefined, afterTool: async () => undefined });

test("registerHooks registers exactly one execute.before and one execute.after", async () => {
  const { ctx, registry } = fakeCtx();
  await registerHooks(ctx, fakeDeps(passingAdmission()));

  assert.equal(registry["execute.before"].length, 1, "one execute.before");
  assert.equal(registry["execute.after"].length, 1, "one execute.after");
});

test("a second registerHooks for the same root replaces the first pair", async () => {
  const { ctx, registry } = fakeCtx();
  const deps = fakeDeps(passingAdmission());

  const first = await registerHooks(ctx, deps);
  const second = await registerHooks(ctx, deps);

  assert.equal(registry["execute.before"].length, 1, "the first before hook is replaced, not duplicated");
  assert.equal(registry["execute.after"].length, 1, "the first after hook is replaced, not duplicated");
  assert.equal(registry["context"].length, 1, "the first context hook is replaced, not duplicated");

  // The second setup owns the live pair: disposing it empties the registry.
  assert.equal(typeof first.dispose, "function");
  assert.equal(typeof second.dispose, "function");
  await second.dispose();

  assert.equal(registry["execute.before"].length, 0, "the live before hook is disposed");
  assert.equal(registry["execute.after"].length, 0, "the live after hook is disposed");
  assert.equal(registry["context"].length, 0, "the live context hook is disposed");
});

test("two different roots each keep their own live registration", async () => {
  const a = fakeCtx();
  const b = fakeCtx();
  const depsA = { ...fakeDeps(passingAdmission()), config: { root: "rootA" } };
  const depsB = { ...fakeDeps(passingAdmission()), config: { root: "rootB" } };

  const hooksA = await registerHooks(a.ctx, depsA);
  const hooksB = await registerHooks(b.ctx, depsB);

  assert.equal(a.registry["execute.before"].length, 1, "rootA has a live before hook");
  assert.equal(b.registry["execute.before"].length, 1, "rootB has a live before hook");

  await hooksA.dispose();
  assert.equal(a.registry["execute.before"].length, 0, "rootA is disposed");
  assert.equal(b.registry["execute.before"].length, 1, "disposing rootA must not touch rootB");

  await hooksB.dispose();
});

test("a dispatch event with a header is passed to admission beforeTool", async () => {
  const { ctx, registry } = fakeCtx();
  const seen = [];
  const admission = {
    beforeTool: async (event) => {
      seen.push(event);
      return undefined;
    },
    afterTool: async () => undefined,
  };
  await registerHooks(ctx, fakeDeps(admission));

  const event = {
    tool: "session_prompt",
    sessionID: "ses_1",
    input: { text: "[t-abc;wt-t-abc] go" },
  };
  await registry["execute.before"][0].fn(event);

  assert.equal(seen.length, 1, "admission.beforeTool must run for a header dispatch");
  assert.match(seen[0].input.text, /^\[t-abc;wt-t-abc\]/);
  assert.equal(seen[0].root, "root1");
});

test("a thrown admission.beforeTool propagates (fail closed)", async () => {
  const { ctx, registry } = fakeCtx();
  const admission = {
    beforeTool: async () => {
      throw new Error("admission exploded");
    },
    afterTool: async () => undefined,
  };
  await registerHooks(ctx, fakeDeps(admission));

  const event = {
    tool: "session_prompt",
    sessionID: "ses_1",
    input: { text: "[t-abc;wt-t-abc] go" },
  };

  await assert.rejects(
    () => registry["execute.before"][0].fn(event),
    /admission exploded/,
    "an admission error must not be swallowed; the dispatch must fail closed",
  );
});
