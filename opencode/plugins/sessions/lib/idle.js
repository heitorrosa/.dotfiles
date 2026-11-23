// Idle watch: one entry per prompted session, resolved by a session.idle event
// or, for sessions owned by another process, a shared fallback poll.

function str(value) {
  return value === undefined || value === null ? "" : String(value);
}

/**
 * @param {{notify:Function, ttlMs?:number, now?:Function, check?:Function,
 *          pollMs?:number, setTimer?:Function, clearTimer?:Function}} opts
 */
export function createIdleWatch({
  notify,
  ttlMs = 1_800_000,
  now = Date.now,
  check = null,
  pollMs = 2000,
  setTimer = setInterval,
  clearTimer = clearInterval,
} = {}) {
  const watched = new Map();
  let timer = null;
  let ticking = false;

  function stopTimer() {
    if (timer !== null) {
      try { clearTimer(timer); } catch { /* ignore */ }
      timer = null;
    }
  }

  function startTimer() {
    if (timer !== null || typeof check !== "function") return;
    timer = setTimer(tick, pollMs);
    if (timer && typeof timer.unref === "function") timer.unref();
  }

  function prune() {
    const cutoff = now() - ttlMs;
    for (const [id, entry] of watched) {
      if (entry.at < cutoff) watched.delete(id);
    }
  }

  async function tick() {
    if (ticking) return;
    ticking = true;
    try {
      prune();
      for (const [id, entry] of watched) {
        let ready = false;
        try { ready = Boolean(await check(id)); } catch { ready = false; }
        // The entry may have been consumed by ingest while check() was pending.
        if (!ready || !watched.has(id)) continue;
        watched.delete(id);
        if (typeof notify === "function") await notify(id, entry);
      }
      if (watched.size === 0) stopTimer();
    } finally {
      ticking = false;
    }
  }

  return {
    /** Arm a watch for targetID. False when the target is missing or is the caller. */
    watch(targetID, callerID, label) {
      const target = str(targetID);
      const caller = str(callerID);
      if (!target || !caller || target === caller) return false;
      watched.set(target, { callerID: caller, label: label ? String(label) : null, at: now() });
      startTimer();
      return true;
    },

    unwatch(targetID) {
      watched.delete(str(targetID));
      if (watched.size === 0) stopTimer();
    },

    prune,

    /** Consume one host event. True only when it woke a watched session. */
    async ingest(event) {
      if (!event || typeof event !== "object") return false;
      const props = event.properties && typeof event.properties === "object" ? event.properties : {};
      const type = event.type || props.type;
      if (type !== "session.idle") return false;
      const sessionID = str(
        event.sessionID || (event.session && event.session.id) || props.sessionID,
      );
      this.prune();
      const entry = sessionID ? watched.get(sessionID) : null;
      if (!entry) return false;
      watched.delete(sessionID);
      if (typeof notify === "function") await notify(sessionID, entry);
      if (watched.size === 0) stopTimer();
      return true;
    },

    size() {
      return watched.size;
    },

    stop() {
      stopTimer();
    },
  };
}
