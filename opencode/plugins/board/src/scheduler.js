// Scheduler: one 1s timer driving queued-task promotion, a liveness pass and
// the periodic ready/review nudge. Pure orchestration; all I/O stays in
// tasks/liveness/store, wake and log are injected.

const DEFAULT_PENDING_NUDGE_MS = 0;
const DEFAULT_PENDING_NUDGE_MAX = 3;

function nonNegative(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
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
  const intervalMs = nonNegative(cfg.pending_nudge_ms, DEFAULT_PENDING_NUDGE_MS);
  const maxPending = nonNegative(cfg.pending_nudge_max, DEFAULT_PENDING_NUDGE_MAX);
  const pending = new Map(); // root -> { at, count }

  function warn(what, e) {
    if (typeof log === "function") log(what, String((e && e.message) || e));
  }

  function targetsFor(root, list) {
    const targets = new Set();
    for (const task of list) {
      const by = task && (task.dispatched_by || task.created_by);
      if (typeof by === "string" && by.startsWith("ses_")) targets.add(by);
    }
    return targets;
  }

  async function pendingNudge(root) {
    // Disabled by default: opt in with pending_nudge_ms > 0.
    if (intervalMs <= 0) return [];
    if (!root || !tasks || typeof tasks.list !== "function") return [];
    let all;
    try {
      all = (await tasks.list(root, {})) || [];
    } catch (e) {
      warn("pendingNudge list failed", e);
      return [];
    }
    const list = all.filter((task) => task && (task.status === "ready" || task.status === "review"));
    if (list.length === 0) {
      pending.delete(root);
      return [];
    }

    const at = now();
    const prev = pending.get(root);
    if (prev && at - prev.at < intervalMs) return [];

    const count = (prev ? prev.count : 0) + 1;
    pending.set(root, { at, count });

    const ready = list.filter((task) => task.status === "ready").length;
    const review = list.length - ready;
    let text = `[board] PENDING: ${ready} ready, ${review} review. Claim or post a verdict.`;
    if (count > maxPending) text += ` Escalated ${count}.`;

    const sent = [];
    for (const target of targetsFor(root, list)) {
      try {
        if (typeof wake === "function") await wake(target, text);
      } catch (e) {
        warn("pendingNudge wake failed", e);
      }
      sent.push(target);
    }
    return sent;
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

  return { tick, start, stop };
}
