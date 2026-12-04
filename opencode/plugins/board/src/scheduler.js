// Scheduler: one 1s timer driving queued-task promotion, a liveness pass and
// the periodic ready/review nudge. Pure orchestration; all I/O stays in
// tasks/liveness/store, wake and log are injected.

const DEFAULT_PENDING_NUDGE_MS = 0;

function nonNegative(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
}

// Pending tasks older than pending_nudge_ms become a footer on board_* tool
// results (hooked in hooks.js), never a chat wake. Pure and injectable so the
// hook and the scheduler share one counting rule.
export async function pendingSummary({ tasks, config = {}, root, now = Date.now } = {}) {
  const cfg = config && typeof config === "object" ? config : {};
  const intervalMs = nonNegative(cfg.pending_nudge_ms, DEFAULT_PENDING_NUDGE_MS);
  if (intervalMs <= 0) return { count: 0, text: "" };
  if (!root || !tasks || typeof tasks.list !== "function") return { count: 0, text: "" };
  let all;
  try {
    all = (await tasks.list(root, {})) || [];
  } catch {
    return { count: 0, text: "" };
  }
  const at = now();
  const count = all.filter((task) => {
    if (!task || (task.status !== "ready" && task.status !== "review")) return false;
    // Review waits on the last post; ready waits on its last status change.
    const since =
      task.status === "review"
        ? task.last_post_at || task.updated_at || task.created_at
        : task.updated_at || task.created_at;
    return at - (Number(since) || 0) >= intervalMs;
  }).length;
  return { count, text: count > 0 ? `[board] ${count} pending task(s); post a verdict or resume them.` : "" };
}

export function createScheduler({
  tasks,
  liveness,
  config = {},
  roots,
  log,
  store,
  wake,
  now = Date.now,
} = {}) {
  let timer = null;
  let running = false;
  const cfg = config && typeof config === "object" ? config : {};

  function warn(what, e) {
    if (typeof log === "function") log(what, String((e && e.message) || e));
  }

  // Exposed for callers (and tests): pending footers never need the tick.
  function summarize(ctx) {
    const root = ctx && typeof ctx === "object" ? ctx.root : ctx;
    return pendingSummary({ tasks, config: cfg, root, now });
  }

  async function pendingNudge(root) {
    // Deliberately inert: pending reminders are footers on board_* tool
    // results (pendingSummary), so nothing is ever delivered as a chat message.
    return [];
  }

  async function tick() {
    // A slow promote/liveness pass skips the next beat instead of stacking.
    if (running) return false;
    running = true;
    try {
      const list = typeof roots === "function" ? roots() || [] : [];
      if (tasks && typeof tasks.promoteReady === "function") {
        for (const root of list) {
          try {
            await tasks.promoteReady(root);
          } catch (e) {
            warn("promoteReady failed", e);
          }
        }
      }
      if (liveness && typeof liveness.tick === "function") {
        try {
          await liveness.tick();
        } catch (e) {
          warn("liveness.tick failed", e);
        }
      }
      for (const root of list) {
        try {
          await pendingNudge(root);
        } catch (e) {
          warn("pendingNudge failed", e);
        }
      }
      return true;
    } finally {
      running = false;
    }
  }

  function start() {
    if (timer) return timer;
    timer = setInterval(() => {
      void tick().catch((e) => warn("scheduler tick failed", e));
    }, 1000);
    if (typeof timer.unref === "function") timer.unref();
    return timer;
  }

  function stop() {
    if (!timer) return;
    clearInterval(timer);
    timer = null;
  }

  return { tick, start, stop, pendingSummary: summarize };
}
