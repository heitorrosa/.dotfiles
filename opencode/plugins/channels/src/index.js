// Channels plugin entry. The ONLY module that imports @opencode/plugin;
// store/tools/wake/outbox are plain Node and tested alone.
// Setup loads config, builds the store, registers the eight tools, starts the
// outbox poller, and returns an idempotent disposer that clears the timer.

import path from "node:path";

import { Plugin } from "@opencode/plugin";
import { Error as ToolError } from "@opencode/plugin/promise/tool";

import { loadConfig } from "./config.js";
import { createStore } from "./store.js";
import { createWake } from "./wake.js";
import { createNudge } from "./nudge.js";
import { registerTools } from "./tools.js";
import { registerChannelsHooks } from "./hooks.js";
import { startOutboxSingleton } from "./outbox.js";

const TAG = "[channels]";
const DISPOSER_KEY = "__opencode_channels_plugin_disposer";

function log(...args) {
  try {
    console.log(TAG, ...args);
  } catch {
    /* fail-open: logging must never break setup */
  }
}

export default Plugin.define({
  id: "channels",
  async setup(ctx) {
    const previous = globalThis[DISPOSER_KEY];
    if (typeof previous === "function") {
      try {
        await previous();
      } catch (e) {
        log("previous disposer failed", String((e && e.message) || e));
      }
    }

    const config = loadConfig(ctx);
    const store = createStore({ dir: config.channels_dir, log });
    await store.init();

    const wakeApi = createWake({ ctx, log, floorMs: config.wake_floor_ms });
    const { wake, wakeSynthetic } = wakeApi;
    const nudge = createNudge({ store, wakeSynthetic, log, afterMs: config.nudge_after_ms });
    await ctx.tool.transform((editor) => registerTools(editor, { store, wake, config, log }));

    const hooks = await registerChannelsHooks(ctx, { store, config, log, toolError: ToolError });

    startOutboxSingleton({
      store,
      dir: path.join(config.channels_dir, "outbox"),
      wake,
      nudge,
      config,
      log,
      intervalMs: config.outbox_poll_ms,
      logFile: path.join(config.channels_dir, "outbox.log"),
    });

    let disposed = false;
    const disposer = async () => {
      if (disposed) return;
      disposed = true;
      // The outbox poller is a process-wide singleton (see outbox.js): do NOT
      // stop it here, or a later role's setup would kill the one that is still
      // serving the GUI. It lives for the process lifetime.
      await hooks.dispose();
      if (globalThis[DISPOSER_KEY] === disposer) delete globalThis[DISPOSER_KEY];
    };
    globalThis[DISPOSER_KEY] = disposer;
    return disposer;
  },
});
