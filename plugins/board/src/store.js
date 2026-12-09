// Board persistence: board messages, task state, locks and atomic JSON I/O.
// ESM, Node built-ins only.

import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { sanitize } from "./ids.js";
import { applyReviewDefaults, migrateLegacyReviews } from "./tasks/rules.js";
import { LOCK_LEASE_DEFAULT_MS, loadConfig } from "./config.js";

const LOCK_WAIT_MS = 20;
const LOCK_RETRIES = 250;
const LOCK_STALE_MS = 10_000;
const LEASE_FILE = "lease.json";

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// Guarded existence probe: EPERM means the process exists but is not ours.
function pidAlive(pid) {
  const n = Number(pid);
  if (!Number.isInteger(n) || n <= 0) return false;
  try {
    process.kill(n, 0);
    return true;
  } catch (err) {
    return Boolean(err && err.code === "EPERM");
  }
}

function blankBoard(root) {
  return { root, next_seq: 1, messages: [], participants: [], dedupe: {}, read_cursors: {} };
}

function blankTasks(root) {
  return { root, next_seq: 1, tasks: {}, order: [] };
}

function normalizeBoard(root, value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return blankBoard(root);
  }
  const board = value;
  if (!Array.isArray(board.messages)) board.messages = [];
  if (typeof board.next_seq !== "number" || !Number.isFinite(board.next_seq)) {
    board.next_seq = 1;
  }
  if (!Array.isArray(board.participants)) board.participants = [];
  if (!board.dedupe || typeof board.dedupe !== "object") board.dedupe = {};
  if (!board.read_cursors || typeof board.read_cursors !== "object" || Array.isArray(board.read_cursors)) {
    board.read_cursors = {};
  }
  board.root = root;
  return board;
}

function normalizeTasks(root, value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return blankTasks(root);
  }
  const state = value;
  if (!state.tasks || typeof state.tasks !== "object" || Array.isArray(state.tasks)) {
    state.tasks = {};
  }
  if (!Array.isArray(state.order)) state.order = Object.keys(state.tasks);
  // Drop stale order entries, append tasks missing from order.
  state.order = state.order.filter((id) => state.tasks[id]);
  for (const id of Object.keys(state.tasks)) {
    if (!state.order.includes(id)) state.order.push(id);
  }
  if (typeof state.next_seq !== "number" || !Number.isFinite(state.next_seq)) {
    state.next_seq = 1;
  }
  if (typeof state.next_task !== "number" || !Number.isFinite(state.next_task)) {
    state.next_task = state.next_seq;
  }
  for (const id of state.order) applyReviewDefaults(state.tasks[id]);
  migrateLegacyReviews(state);
  state.root = root;
  return state;
}

/**
 * Resolve a wake target to a session id. "ALL" and "main" are never sessions.
 * A `ses_` id passes through. A board root is reverse-resolved through the
 * bind map, so a root wake reaches the session bound to it. Otherwise a task
 * id is looked up through getTask(root, id).
 */
export function resolveWakeTarget(target, { bind = {}, roots = [], getTask } = {}) {
  if (!target) return null;
  const t = String(target);
  if (t === "ALL" || t === "main") return null;
  if (t.startsWith("ses")) return t;
  for (const [sessionId, value] of Object.entries(bind || {})) {
    if (value === t || (value && typeof value === "object" && value.root === t)) return sessionId;
  }
  if (typeof getTask === "function") {
    for (const root of roots || []) {
      try {
        const task = getTask(root, t);
        if (task && task.session_id) return task.session_id;
      } catch {
        /* next root */
      }
    }
  }
  return null;
}

/**
 * Per-session read cursor, stored on the board record. The cursor is the seq
 * of the last message board_read actually returned; only board_read advances
 * it. Absent/garbage reads as 0 (nothing read yet).
 */
export function lastReadSeq(board, sessionID) {
  const map = board && board.read_cursors;
  const value = map && typeof map === "object" ? map[String(sessionID == null ? "" : sessionID)] : undefined;
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

export function markRead(board, sessionID, seq) {
  const sid = String(sessionID == null ? "" : sessionID);
  const n = Number(seq);
  if (!sid || !Number.isFinite(n) || n <= 0) return lastReadSeq(board, sid);
  if (!board.read_cursors || typeof board.read_cursors !== "object" || Array.isArray(board.read_cursors)) {
    board.read_cursors = {};
  }
  const next = Math.max(lastReadSeq(board, sid), Math.floor(n));
  board.read_cursors[sid] = next;
  return next;
}

export class BoardStore {
  constructor({ dir, lock_lease_ms: leaseMs } = {}) {
    this.dir =
      dir && typeof dir === "string"
        ? dir
        : path.join(os.homedir(), ".local", "share", "opencode", "board");
    const configured = leaseMs == null ? loadConfig({}).lock_lease_ms : leaseMs;
    const n = Number(configured);
    this.lockLeaseMs =
      configured != null && Number.isFinite(n) && n >= 0 ? n : LOCK_LEASE_DEFAULT_MS;
  }

  boardPath(root) {
    return path.join(this.dir, `${root}.json`);
  }

  tasksPath(root) {
    return path.join(this.dir, `${root}.tasks.json`);
  }

  metricsDir(root) {
    return path.join(this.dir, `${root}.metrics`);
  }

  forksPath() {
    return path.join(this.dir, "..", "sessions", "forks.json");
  }

  lockPath(root) {
    return path.join(this.dir, `${root}.lock`);
  }

  readText(p, fallback = null) {
    try {
      return fs.readFileSync(p, "utf8");
    } catch {
      return fallback;
    }
  }

  readJson(p, fallback = null) {
    try {
      const raw = fs.readFileSync(p, "utf8");
      const value = JSON.parse(raw);
      return value === undefined ? fallback : value;
    } catch {
      return fallback;
    }
  }

  writeJsonAtomic(p, value) {
    fs.mkdirSync(path.dirname(p), { recursive: true });
    const tmp = `${p}.${process.pid}.${Date.now().toString(36)}.tmp`;
    try {
      fs.writeFileSync(tmp, JSON.stringify(value));
      fs.renameSync(tmp, p);
    } catch (err) {
      try {
        fs.rmSync(tmp, { force: true });
      } catch {
        /* ignore cleanup failure */
      }
      throw err;
    }
  }

  appendLine(p, value) {
    fs.mkdirSync(path.dirname(p), { recursive: true });
    const line = typeof value === "string" ? value : JSON.stringify(value);
    fs.appendFileSync(p, `${line}\n`);
  }

  readBoard(root) {
    return normalizeBoard(root, this.readJson(this.boardPath(root), null));
  }

  writeBoard(root, board) {
    this.writeJsonAtomic(this.boardPath(root), board);
    return board;
  }

  readTasks(root) {
    return normalizeTasks(root, this.readJson(this.tasksPath(root), null));
  }

  writeTasks(root, state) {
    this.writeJsonAtomic(this.tasksPath(root), state);
    return state;
  }

  // Bind file lives next to the board files: { <sanitized session id>: <root> }.
  bindPath() {
    return path.join(path.dirname(this.boardPath("__bind__")), "bind.json");
  }

  readBind() {
    const value = this.readJson(this.bindPath(), {});
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  }

  writeBind(bind) {
    this.writeJsonAtomic(this.bindPath(), bind);
  }

  // A caller may act on a root if it is the root session itself, if it holds a
  // bind for that root, or if some task under the root is already bound to it
  // (an attached/running child is a participant even before its bind lands).
  isCallerAuthorized(root, callerSessionId) {
    const caller = String(callerSessionId == null ? "" : callerSessionId);
    if (!caller) return true;
    if (caller === String(root)) return true;
    const entry = this.readBind()[sanitize(caller)];
    if (entry === root || (entry && typeof entry === "object" && entry.root === root)) return true;
    try {
      const state = this.readTasks(root);
      for (const id of state.order || Object.keys(state.tasks)) {
        const task = state.tasks[id];
        if (task && task.session_id === caller) return true;
      }
    } catch {
      /* unreadable tasks: fall through to deny */
    }
    return false;
  }

  // True when a caller is a participant bound to the root but is not the root
  // session itself: a bind entry for the root, or the session of any task under
  // it. Used to keep bound participants from acting as "main" on a verdict.
  isSessionBoundToRoot(root, callerSessionId) {
    const caller = String(callerSessionId == null ? "" : callerSessionId);
    if (!caller || caller === String(root)) return false;
    const entry = this.readBind()[sanitize(caller)];
    if (entry === root || (entry && typeof entry === "object" && entry.root === root)) return true;
    try {
      const state = this.readTasks(root);
      for (const id of state.order || Object.keys(state.tasks)) {
        const task = state.tasks[id];
        if (task && task.session_id === caller) return true;
      }
    } catch {
      /* unreadable tasks: treat as unbound */
    }
    return false;
  }

  // True when the caller may act as "main" for this root. The root is often a
  // board name, not a session id, so equality alone is not enough: a top-level
  // session (no parentID) bound to the root, or the root's recorded owner, also
  // counts. parentID comes from the host session record, never the bind map, so
  // a child cannot pass by claiming the root. Without that record we refuse.
  async isCallerMain(root, callerSessionId, getSession) {
    const caller = String(callerSessionId == null ? "" : callerSessionId);
    const r = String(root == null ? "" : root);
    if (!caller) return false;
    if (caller === r) return true;
    let record = null;
    if (typeof getSession === "function") {
      try {
        record = await getSession(caller);
      } catch {
        record = null;
      }
    }
    if (!record || typeof record !== "object") return false;
    const inner = record.data && typeof record.data === "object" ? record.data : record;
    const parent = inner.parentID || inner.parentId || inner.parent_id || inner.parent || null;
    if (parent) return false;
    const entry = this.readBind()[sanitize(caller)];
    if (entry === r || (entry && typeof entry === "object" && entry.root === r)) return true;
    const board = this.readBoard(r);
    const owner = board && board.owner != null ? String(board.owner) : null;
    return owner !== null && owner === caller;
  }

  leasePath(root) {
    return path.join(this.lockPath(root), LEASE_FILE);
  }

  readLease(dir) {
    const value = this.readJson(path.join(dir, LEASE_FILE), null);
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const pid = Number(value.pid);
    const heartbeat = Number(value.heartbeat_at);
    if (!Number.isInteger(pid) || pid <= 0 || !Number.isFinite(heartbeat)) return null;
    return {
      pid,
      hostname: String(value.hostname == null ? "" : value.hostname),
      acquired_at: Number(value.acquired_at) || heartbeat,
      heartbeat_at: heartbeat,
    };
  }

  writeLease(dir, lease) {
    this.writeJsonAtomic(path.join(dir, LEASE_FILE), lease);
  }

  // Refresh the heartbeat of the lease this process holds. Safe to call from
  // inside a critical section; a no-op when the lock is not ours.
  renewLease(root) {
    const dir = this.lockPath(root);
    const current = this.readLease(dir);
    if (!current || current.pid !== process.pid) return null;
    const now = Date.now();
    this.writeLease(dir, { ...current, heartbeat_at: now });
    return now;
  }

  // True when the lock dir was stale and has been removed.
  tryTakeOver(dir) {
    const lease = this.readLease(dir);
    if (lease) {
      const sameHost = lease.hostname === os.hostname();
      const expired = Date.now() - lease.heartbeat_at > this.lockLeaseMs;
      // A dead owner is safe to displace at once; a live owner is never
      // displaced on this host, even with a stale heartbeat. Across hosts the
      // pid cannot be probed, so only an expired heartbeat decides.
      const canTake = sameHost ? !pidAlive(lease.pid) : expired;
      if (!canTake) return false;
    } else {
      // Older locks without a lease file keep the mtime rule.
      try {
        const stat = fs.statSync(dir);
        if (Date.now() - stat.mtimeMs <= LOCK_STALE_MS) return false;
      } catch {
        return true; // Lock vanished; retry immediately.
      }
    }
    try {
      fs.rmSync(dir, { recursive: true, force: true });
      return true;
    } catch {
      return false; // another process may have released it
    }
  }

  releaseLock(dir) {
    try {
      fs.rmSync(path.join(dir, LEASE_FILE), { force: true });
    } catch {
      /* lease already gone */
    }
    try {
      fs.rmdirSync(dir);
    } catch {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch {
        /* lock already gone */
      }
    }
  }

  /**
   * mkdir-based mutex per root, guarded by a heartbeat lease. A lock is taken
   * over only when its owner is provably gone: the lease heartbeat expired
   * (cross-host) or the owner pid is dead (same host). Locks without a lease
   * file fall back to the old mtime rule. Returns the awaited result of fn.
   */
  async withLock(root, fn) {
    const dir = this.lockPath(root);
    fs.mkdirSync(this.dir, { recursive: true });

    let acquired = false;
    for (let attempt = 0; attempt < LOCK_RETRIES && !acquired; attempt++) {
      try {
        fs.mkdirSync(dir);
        acquired = true;
        break;
      } catch (err) {
        if (err && err.code === "ENOENT") {
          fs.mkdirSync(this.dir, { recursive: true });
        } else if (err && err.code !== "EEXIST") {
          throw err;
        }
      }

      if (this.tryTakeOver(dir)) continue;
      await sleep(LOCK_WAIT_MS);
    }

    if (!acquired) {
      const err = new Error(`lock busy for root '${root}'`);
      err.code = "ELOCKED";
      throw err;
    }

    const now = Date.now();
    const lease = {
      pid: process.pid,
      hostname: os.hostname(),
      acquired_at: now,
      heartbeat_at: now,
    };
    try {
      this.writeLease(dir, lease);
    } catch {
      /* the lock dir still serializes us */
    }

    try {
      // Critical section entry: refresh before running the caller's work.
      try {
        this.writeLease(dir, { ...lease, heartbeat_at: Date.now() });
      } catch {
        /* best effort */
      }
      return await fn();
    } finally {
      this.releaseLock(dir);
    }
  }
}
