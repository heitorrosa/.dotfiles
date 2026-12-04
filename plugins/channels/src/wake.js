// Wake delivery: one aggregated line per session, floored on disk.
// No message bodies, no prompt-prefix injection.
import {
  appendFileSync,
  mkdirSync,
  readFileSync,
  renameSync,
  writeFileSync,
} from "node:fs";
import { dirname, join } from "node:path";

const DEFAULT_LOG =
  "C:/Users/Administrator/.local/share/opencode/channels/wake.log";

export function formatWake({ total = 0, channels = [] } = {}) {
  const parts = channels.map((c) => `#${c.name}(${c.unread})`).join(", ");
  return `[channels] ${total} unread: ${parts}. Use channel_read.`;
}

function targetId(t) {
  if (typeof t === "string") return t;
  if (!t) return null;
  if (typeof t.sessionID === "string") return t.sessionID;
  if (typeof t.member_id === "string") return t.member_id;
  if (typeof t.id === "string") return t.id;
  return null;
}

export function createWake({
  ctx,
  log = () => {},
  floorMs = 60000,
  now = Date.now,
  logPath = DEFAULT_LOG,
  statePath,
} = {}) {
  const last = new Map();
  const stateFile = statePath || join(dirname(logPath), "wake-state.json");

  // Load persisted floor; a missing or corrupt file must never break startup.
  try {
    const parsed = JSON.parse(readFileSync(stateFile, "utf8"));
    const stored = parsed && parsed.last;
    if (stored && typeof stored === "object") {
      for (const [id, ts] of Object.entries(stored)) {
        const n = Number(ts);
        if (Number.isFinite(n)) last.set(id, n);
      }
    }
  } catch {
    // no state yet or unreadable: start with an empty floor
  }

  // Write tmp then rename so a crash never leaves a half-written file.
  function persist() {
    if (!(floorMs > 0)) return;
    try {
      mkdirSync(dirname(stateFile), { recursive: true });
      const tmp = `${stateFile}.tmp`;
      writeFileSync(tmp, JSON.stringify({ last: Object.fromEntries(last) }));
      renameSync(tmp, stateFile);
    } catch {
      // persistence must never break delivery
    }
  }

  // One JSON line per delivery attempt; never throws.
  function writeLog(sessionID, ok, error, delivery = "steer") {
    try {
      mkdirSync(dirname(logPath), { recursive: true });
      const rec = { t: now(), sessionID, ok, delivery };
      if (error !== undefined) rec.error = error;
      appendFileSync(logPath, JSON.stringify(rec) + "\n");
    } catch {
      // logging must never break delivery
    }
  }

  // Returns a reason: delivered | failed | no_api.
  // The session.prompt endpoint body is flat { text }, so try that shape first;
  // the nested { prompt: { text } } form is kept as a second try, synthetic last.
  async function deliver(sessionID, text) {
    const api = ctx && ctx.session;
    if (!api) return "no_api";
    const attempts = [];
    if (typeof api.prompt === "function") {
      attempts.push(() => api.prompt({ sessionID, text, delivery: "steer" }));
      attempts.push(() =>
        api.prompt({ sessionID, prompt: { text }, delivery: "steer" }),
      );
    }
    // synthetic() injects a message without starting a turn; wrong for a nudge,
    // so it is only a fallback when prompt() is missing or all shapes throw.
    if (typeof api.synthetic === "function") {
      attempts.push(() => api.synthetic({ sessionID, text }));
    }
    for (const attempt of attempts) {
      try {
        await Promise.resolve(attempt());
        writeLog(sessionID, true);
        return "delivered";
      } catch (e) {
        const msg = String((e && e.message) || e);
        log("wake failed", sessionID, msg);
        writeLog(sessionID, false, msg);
      }
    }
    return "failed";
  }

  // Returns a reason: delivered | failed | no_api.
  // Pure synthetic delivery: injects a part without starting a turn. Used for
  // the passive "new message" nudge, which must never force a reply.
  async function deliverSynthetic(sessionID, text) {
    const api = ctx && ctx.session;
    if (!api) return "no_api";
    // synthetic absent: fail, never fall back to a turn-starting prompt.
    if (typeof api.synthetic !== "function") return "failed";
    try {
      await Promise.resolve(api.synthetic({ sessionID, text }));
      writeLog(sessionID, true, undefined, "synthetic");
      return "delivered";
    } catch (e) {
      const msg = String((e && e.message) || e);
      log("wake synthetic failed", sessionID, msg);
      writeLog(sessionID, false, msg, "synthetic");
      return "failed";
    }
  }

  // targets: session ids (strings or objects); only "ses_" ids are deliverable
  // (the human "user" seat polls the files and is never woken).
  // Returns one {sessionID, ok, reason} per usable target.
  async function run(targets, text, send) {
    const at = now();
    const results = [];
    const seen = new Set();
    for (const t of targets || []) {
      const id = targetId(t);
      if (!id) continue;
      if (!id.startsWith("ses_") || seen.has(id)) {
        results.push({ sessionID: id, ok: false, reason: "skipped" });
        continue;
      }
      seen.add(id);
      if (floorMs > 0 && last.has(id) && at - last.get(id) < floorMs) {
        results.push({ sessionID: id, ok: false, reason: "floored" });
        continue;
      }
      last.set(id, at);
      persist();
      const reason = await send(id, text);
      results.push({ sessionID: id, ok: reason === "delivered", reason });
    }
    return results;
  }

  async function wake(targets = [], text = "") {
    return run(targets, text, deliver);
  }

  // Shares the same per-target 60 s floor as wake(), so a message inside the
  // floor is dropped rather than queued.
  async function wakeSynthetic(targets = [], text = "") {
    return run(targets, text, deliverSynthetic);
  }

  // Exposed on the wake function so callers that only receive `wake` (the tool
  // registry and the outbox poller) can reach the synthetic path without a
  // second constructor argument.
  wake.synthetic = wakeSynthetic;

  return { wake, wakeSynthetic, last };
}
