// Liveness: fan-in of session.* events into one in-memory map, stall rules,
// and rate-limited synthetic nudges. No @opencode/plugin import, no direct
// ctx.session calls: the only outbound channel is the injected `wake`.

import { ingest, seed } from "./events.js";
import { isLive, snapshot } from "./flags.js";
import { onSessionIdle, tick } from "./tick.js";

const DEFAULTS = {
  root: null,
  stall_idle_ms: 300000,
  stall_board_ms: 600000,
  unattached_ms: 120000,
  nudge_after_ms: 180000,
  nudge_interval_ms: 60000,
  max_nudges: 3,
  loop_threshold: 5,
  no_progress_steps: 3,
  await_verdict_ms: 300000,
  no_message_quiet_ms: 10000,
};

export function createLiveness({ store, tasks, config = {}, wake, now = Date.now, resolveRoot } = {}) {
  const cfg = { ...DEFAULTS, ...config };
  const sessions = new Map();
  const state = { ticking: false, stopped: false, timer: null };

  // config.root is the explicit override; otherwise the root resolved from the
  // session bind at ingest time. Never invent a root.
  function rootFor(sessionId) {
    if (cfg.root) return cfg.root;
    if (typeof resolveRoot === "function") {
      try {
        return resolveRoot(sessionId) || null;
      } catch {
        return null;
      }
    }
    return null;
  }

  function rootOf(record) {
    return (record && record.root) || cfg.root || null;
  }

  const ctx = { cfg, sessions, tasks, store, wake, now, log: undefined, state, rootFor, rootOf };

  return {
    ingest: (event) => ingest(ctx, event),
    tick: () => tick(ctx),
    onSessionIdle: (sessionId) => onSessionIdle(ctx, sessionId),
    snapshot: (sessionId) => snapshot(ctx, sessionId),
    seed: (sessionId, patch = {}) => seed(ctx, sessionId, patch),
    stop() {
      state.stopped = true;
      if (state.timer) {
        clearInterval(state.timer);
        state.timer = null;
      }
    },
    setTimer(handle) {
      state.timer = handle;
      return state.timer;
    },
    isLive: (root) => isLive(ctx, root),
  };
}

export { DEFAULTS as LIVENESS_DEFAULTS };
