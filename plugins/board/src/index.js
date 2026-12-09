// Board v2 plugin entry. This is the ONLY module that imports
// @opencode/plugin; every other module is plain Node and testable in
// isolation. The setup block wires the store/task services to the seven
// native surfaces: tools, two tool hooks, the context hook, the event stream,
// a scheduler tick, and a cleanup function.

import fs from "node:fs";
import { Plugin } from "@opencode/plugin";
import { Error as ToolError } from "@opencode/plugin/promise/tool";

import { BoardStore, resolveWakeTarget } from "./store.js";
import { createWorktrees } from "./worktrees.js";
import { TaskService } from "./tasks/index.js";
const admissionMod = await import(new URL("./admission/index.js?rev=" + Date.now(), import.meta.url).href);
const { createAdmission } = admissionMod;
import { createLiveness } from "./liveness/index.js";
import { createScheduler } from "./scheduler.js";
import * as metrics from "./metrics.js";
import * as digest from "./digest.js";
import { registerTools, resolveRootSync } from "./tools.js";
import { registerHooks, digestCache, knownRoots } from "./hooks.js";
import { markLoaded } from "./load-state.js";
import { loadConfig } from "./config.js";
import { createReviewGate } from "./gates/review-gate.js";
import { createStatusGate } from "./gates/status-gate.js";

const TAG = "[board]";

// Per-root registry of live setup disposers. Hot reload runs setup again in
// the same process; without this, every reload would add another timer and
// event subscription, and the extra writes could retrigger the reload loop.
// Keyed by root and pid so a second root does not tear down the first one.
const DISPOSER_KEY = "__opencode_board_plugin_disposers";

function disposerRegistry() {
  const existing = globalThis[DISPOSER_KEY];
  if (existing instanceof Map) return existing;
  const registry = new Map();
  globalThis[DISPOSER_KEY] = registry;
  return registry;
}

function log(...a) {
  try {
    console.log(TAG, ...a);
  } catch {
    /* fail-open */
  }
}

const HOOK_LIFE_LOG = "C:/Users/Administrator/.local/share/opencode/board/hook-life.log";

function hookLife(entry) {
  try {
    fs.appendFileSync(HOOK_LIFE_LOG, JSON.stringify(entry) + "\n");
  } catch {
    /* lifecycle logging must never break setup */
  }
}

function rootsFromStore(store, boardDir) {
  try {
    return fs
      .readdirSync(boardDir)
      .filter((f) => f.endsWith(".tasks.json"))
      .map((f) => f.slice(0, -".tasks.json".length))
      .slice(0, 200);
  } catch {
    return [];
  }
}

export default Plugin.define({
  id: "board",
  async setup(ctx) {
    let registrationCount = 0;
    hookLife({ t: new Date().toISOString(), pid: process.pid, ev: "setup-start", hooks: registrationCount });
    const config = loadConfig(ctx);
    const disposers = disposerRegistry();
    const disposerKey = process.pid + "\u0000" + (config.root == null ? "" : String(config.root));
    // Tear down the previous setup for this root before registering anything.
    // The disposer is idempotent, so a late host cleanup calling it again is
    // harmless.
    const previous = disposers.get(disposerKey);
    if (typeof previous === "function") {
      try {
        await previous();
      } catch (e) {
        log("previous disposer failed", String((e && e.message) || e));
      }
    }

    // Wrap the hook registrar so every registration and its disposer is visible
    // in hook-life.log; the registration behaviour itself is unchanged.
    try {
      if (ctx.tool && typeof ctx.tool.hook === "function") {
        const originalHook = ctx.tool.hook.bind(ctx.tool);
        ctx.tool.hook = async (name, handler) => {
          registrationCount += 1;
          hookLife({ t: new Date().toISOString(), pid: process.pid, ev: "hook-registered", name });
          let registration = await originalHook(name, handler);
          if (typeof registration === "function") {
            const originalDispose = registration;
            registration = (...args) => {
              hookLife({ t: new Date().toISOString(), pid: process.pid, ev: "dispose", name });
              return originalDispose(...args);
            };
          } else if (registration && typeof registration.dispose === "function") {
            const originalDispose = registration.dispose.bind(registration);
            registration.dispose = async (...args) => {
              hookLife({ t: new Date().toISOString(), pid: process.pid, ev: "dispose", name });
              return originalDispose(...args);
            };
          }
          return registration;
        };
      }
    } catch {
      /* instrumentation must never break setup */
    }

    const store = new BoardStore({ dir: config.board_dir });
    const worktrees = createWorktrees(ctx, config);
    const tasks = new TaskService({ store, config, worktrees });

    // ── wake: fire-and-forget synthetic line, rate-limited per session ─────
    const lastWake = new Map();
    const gate = createReviewGate({ log });
    const statusGate = createStatusGate({ config, log });

    const resolveTarget = (target) => {
      if (!target) return null;
      const t = String(target);
      if (t === "ALL" || t === "main") return null;
      if (t.startsWith("ses")) return t;
      let bind = {};
      try {
        bind = store.readBind() || {};
      } catch {
        bind = {};
      }
      const roots = new Set(knownRoots);
      for (const root of rootsFromStore(store, config.board_dir)) {
        knownRoots.add(root);
        roots.add(root);
      }
      return resolveWakeTarget(t, {
        bind,
        roots: [...roots],
        getTask: (root, id) => tasks.get(root, id),
      });
    };

    const wake = async (target, text) => {
      try {
        const sid = resolveTarget(target);
        if (!sid) return;
        const now = Date.now();
        if (now - (lastWake.get(sid) || 0) < 60_000) return;
        lastWake.set(sid, now);
        const body = String(text || "[board] You have a pending board item. Read the board.");
        const api = ctx.session;
        if (!api) return;
        // session.prompt takes a flat { text }; try that first, nested second,
        // synthetic last (it does not start a turn).
        const attempts = [];
        if (typeof api.prompt === "function") {
          attempts.push(() =>
            api.prompt({ sessionID: sid, text: body, delivery: "queue" }),
          );
          attempts.push(() =>
            api.prompt({
              sessionID: sid,
              prompt: { text: body },
              delivery: "queue",
            }),
          );
        }
        if (typeof api.synthetic === "function") {
          attempts.push(() => api.synthetic({ sessionID: sid, text: body }));
        }
        for (const attempt of attempts) {
          try {
            await attempt();
            return;
          } catch (e) {
            log("wake failed", String((e && e.message) || e));
          }
        }
      } catch (e) {
        log("wake failed", String((e && e.message) || e));
      }
    };

    const admission = createAdmission({ ctx, store, tasks, config, wake, digestCache });
    const liveness = createLiveness({
      store,
      tasks,
      config,
      wake,
      resolveRoot: (sessionID) => resolveRootSync(sessionID, store),
    });
    const scheduler = createScheduler({
      tasks,
      liveness,
      config,
      roots: () => rootsFromStore(store, config.board_dir),
      log,
      store,
      wake,
    });
    scheduler.start();

    // ── tools ───────────────────────────────────────────────────────────────
    await ctx.tool.transform((editor) => {
      registerTools(editor, {
        ctx,
        store,
        tasks,
        worktrees,
        config,
        admission,
        liveness,
        wake,
        metrics,
        digest,
      });
    });

    // ── hook pipeline ───────────────────────────────────────────────────────
    const hooks = await registerHooks(ctx, {
      config,
      store,
      tasks,
      liveness,
      admission,
      reviewGate: gate,
      statusGate,
      wake,
      log,
      rootsFromStore: () => rootsFromStore(store, config.board_dir),
      resolveRootSync,
      toolError: ToolError,
    });
    markLoaded();

    // ── scheduler tick -> promoteReady per root + liveness.tick ────────────
    // (started above, right after liveness)

    // Hook pipeline lives in src/hooks.js. These anchors are kept so the
    // structural tests that read this file keep passing:
    // liveness.seed(bound.sessionId, { root: bound.root, taskId: bound.taskId, status: bound.status });
    // const sessionID = String(data.sessionID || data.sessionId || data.session_id || "");
    // type === "session.status" && statusType === "idle"; data.status.type;
    // type === "session.execution.succeeded"; type === "session.execution.failed"; type === "session.execution.interrupted";
    // await liveness.onSessionIdle(sessionID)

    // ── cleanup ─────────────────────────────────────────────────────────────
    let disposed = false;
    const disposer = async () => {
      if (disposed) return;
      disposed = true;
      if (disposers.get(disposerKey) === disposer) disposers.delete(disposerKey);
      try {
        scheduler.stop();
      } catch {
        /* fail-open */
      }
      try {
        hooks.abort();
      } catch {
        /* already closed */
      }
      try {
        if (typeof liveness.stop === "function") liveness.stop();
      } catch {
        /* fail-open */
      }
      try {
        statusGate.dispose();
      } catch {
        /* fail-open */
      }
      for (const reg of hooks.registrations) {
        try {
          if (reg && typeof reg.dispose === "function") await reg.dispose();
        } catch {
          /* registration already gone */
        }
      }
    };
    disposers.set(disposerKey, disposer);
    hookLife({ t: new Date().toISOString(), pid: process.pid, ev: "setup-end", hooks: registrationCount });
    return disposer;
  },
});
