// Channels persistence. Frozen factory contract:
//   createStore({dir, now = Date.now, log = () => {}})
//     async init/list/get/create/join/leave/addMember/removeMember/archive/
//     post/read/markRead/touch
// Errors carry .code in {no_channel, no_member, already_member, not_owner,
// label_taken}.
//
// Storage (CHANNELS_DIR):
//   index.json          {version,channels:{<id>:channel}}  atomic tmp+rename
//   messages/<id>.jsonl append-only message rows
//   state/<id>.json     {seq} authoritative sequence
//   outbox/             GUI -> server dropbox (drained by outbox.js)

import fs from "node:fs";
import path from "node:path";

import { newChannelId, newMessageId } from "./ids.js";
import { defaultChannelsDir } from "./config.js";

function readJson(p, fallback) {
  try {
    const raw = fs.readFileSync(p, "utf8");
    if (!raw.trim()) return fallback;
    const value = JSON.parse(raw);
    return value === undefined ? fallback : value;
  } catch {
    return fallback;
  }
}

function clone(value) {
  return value == null ? value : JSON.parse(JSON.stringify(value));
}

function fail(code, message) {
  const err = new Error(message || code);
  err.code = code;
  throw err;
}

function blankIndex() {
  return { version: 1, channels: {} };
}

function writeAtomic(p, value) {
  fs.mkdirSync(path.dirname(p), { recursive: true });
  const tmp = `${p}.${process.pid}.${Math.random().toString(36).slice(2)}.tmp`;
  try {
    fs.writeFileSync(tmp, JSON.stringify(value, null, 2));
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

function seat(memberId, label, kind, ts, lastReadSeq) {
  return {
    member_id: memberId,
    label: String(label == null || label === "" ? memberId : label),
    kind: kind === "user" ? "user" : "session",
    joined_at: ts,
    last_read_seq: Math.max(0, Number(lastReadSeq) || 0),
    last_nudge_seq: 0,
    last_seen_ms: ts,
  };
}

export function createStore({ dir, now = Date.now, log = () => {} } = {}) {
  const root = dir && typeof dir === "string" ? dir : defaultChannelsDir();
  const chainByChannel = new Map();
  let indexChain = Promise.resolve();
  let index = null;
  // Cached index.json stat, used to detect out-of-process rewrites.
  let indexStat = null;
  // Posts only touch seq/last_seen, which state/<id>.json makes redundant, so
  // persist them lazily instead of rewriting index.json on every post.
  let indexDirty = false;
  let flushTimer = null;
  const FLUSH_MS = 250;
  // Lazily built per-channel message lookup, invalidated on append.
  const msgIndex = new Map();

  const indexPath = () => path.join(root, "index.json");
  const messagesDir = () => path.join(root, "messages");
  const messagesPath = (id) => path.join(messagesDir(), `${id}.jsonl`);
  const stateDir = () => path.join(root, "state");
  const statePath = (id) => path.join(stateDir(), `${id}.json`);

  function normalizeIndex(loaded) {
    const value =
      loaded && typeof loaded === "object" && !Array.isArray(loaded) ? loaded : blankIndex();
    if (!value.channels || typeof value.channels !== "object" || Array.isArray(value.channels)) {
      value.channels = {};
    }
    if (value.version == null) value.version = 1;
    // Backfill the nudge cursor on seats written before it existed.
    for (const ch of Object.values(value.channels)) {
      if (!ch || !ch.members) continue;
      for (const m of Object.values(ch.members)) {
        if (m && m.last_nudge_seq == null) m.last_nudge_seq = 0;
      }
    }
    return value;
  }

  function statIndex() {
    return statFile(indexPath());
  }

  function statFile(p) {
    try {
      const s = fs.statSync(p);
      return { mtimeMs: s.mtimeMs, size: s.size };
    } catch {
      return null;
    }
  }

  function sameStat(a, b) {
    return a != null && b != null && a.mtimeMs === b.mtimeMs && a.size === b.size;
  }

  // Parsed index, re-read only when the file changes underneath us. Never
  // clobber a pending in-memory write (we are ahead of the file).
  function currentIndex() {
    if (indexDirty) return index;
    const stat = statIndex();
    if (index != null && sameStat(stat, indexStat)) return index;
    index = normalizeIndex(readJson(indexPath(), null));
    indexStat = stat;
    return index;
  }

  const ready = (async () => {
    for (const d of [root, messagesDir(), stateDir(), path.join(root, "outbox")]) {
      fs.mkdirSync(d, { recursive: true });
    }
    index = normalizeIndex(readJson(indexPath(), null));
    indexStat = statIndex();
  })();

  // Serialize every index.json read-modify-write. Message posts take the
  // per-channel chain first, then this one, to stamp last_seen/seq.
  function withIndex(fn) {
    const run = indexChain.then(fn);
    indexChain = run.then(
      () => {},
      () => {},
    );
    return run;
  }

  function withChannel(id, fn) {
    const prev = chainByChannel.get(id) || Promise.resolve();
    const run = prev.then(fn);
    chainByChannel.set(
      id,
      run.then(
        () => {},
        () => {},
      ),
    );
    return run;
  }

  // Write the dirty index now. Membership changes and cursors call this.
  function flushIndex() {
    if (flushTimer) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    if (!indexDirty || index == null) return index;
    writeAtomic(indexPath(), index);
    indexStat = statIndex();
    indexDirty = false;
    return index;
  }

  // Mark dirty and write at most once per FLUSH_MS. An unref'd timer must not
  // keep the process alive; close() flushes whatever is pending.
  function writeIndex() {
    indexDirty = true;
    if (flushTimer) return index;
    flushTimer = setTimeout(() => {
      flushTimer = null;
      try {
        flushIndex();
      } catch (err) {
        log(`channels: index flush failed ${String((err && err.message) || err)}`);
      }
    }, FLUSH_MS);
    if (typeof flushTimer.unref === "function") flushTimer.unref();
    return index;
  }

  function close() {
    flushIndex();
  }

  function readState(id) {
    const value = readJson(statePath(id), null);
    return { seq: Number.isFinite(value && value.seq) ? value.seq : 0 };
  }

  function writeState(id, state) {
    writeAtomic(statePath(id), state);
    return state;
  }

  function readMessages(id) {
    let raw;
    try {
      raw = fs.readFileSync(messagesPath(id), "utf8");
    } catch {
      return [];
    }
    const out = [];
    for (const line of raw.split("\n")) {
      const text = line.trim();
      if (!text) continue;
      try {
        out.push(JSON.parse(text));
      } catch {
        /* skip a torn trailing line */
      }
    }
    return out;
  }

  // Parsed rows plus id/client_key lookups, rebuilt only when the jsonl changes.
  function messageCache(id) {
    const stat = statFile(messagesPath(id));
    const hit = msgIndex.get(id);
    if (hit && sameStat(stat, hit.stat)) return hit;
    const rows = readMessages(id);
    const byId = new Map();
    const byKey = new Map();
    for (const m of rows) {
      if (!m || m.id == null) continue;
      byId.set(m.id, m);
      if (m.client_key != null && !byKey.has(m.client_key)) byKey.set(m.client_key, m);
    }
    const entry = { stat, rows, byId, byKey };
    msgIndex.set(id, entry);
    return entry;
  }

  function appendMessage(id, msg) {
    fs.mkdirSync(messagesDir(), { recursive: true });
    fs.appendFileSync(messagesPath(id), JSON.stringify(msg) + "\n");
    msgIndex.delete(id);
    return msg;
  }

  function publicChannel(ch) {
    const copy = clone(ch);
    copy.seq = readState(ch.id).seq;
    if (!copy.members || typeof copy.members !== "object") copy.members = {};
    return copy;
  }

  function getChannel(id) {
    return currentIndex().channels[id];
  }

  // Membership changes are rare and must be durable immediately.
  function persistIndex() {
    indexDirty = true;
    return flushIndex();
  }

  // --- public API -----------------------------------------------------------

  async function init() {
    await ready;
    return api;
  }

  async function list(memberId) {
    await ready;
    const out = [];
    for (const ch of Object.values(currentIndex().channels)) {
      if (memberId && !(ch.members && ch.members[memberId])) continue;
      out.push(publicChannel(ch));
    }
    return out;
  }

  async function get(id) {
    await ready;
    const ch = getChannel(id);
    if (!ch) fail("no_channel", `no channel ${id}`);
    return publicChannel(ch);
  }

  async function create({ name, created_by, member_id, label, kind = "session" } = {}) {
    await ready;
    const owner = created_by || member_id;
    if (!owner) throw new Error("create requires created_by");
    const id = newChannelId(now());
    const ts = now();
    const ch = {
      id,
      name: String(name == null || name === "" ? id : name),
      created_by: owner,
      created_at: ts,
      archived: false,
      seq: 0,
      members: { [owner]: seat(owner, label || owner, kind, ts, 0) },
    };
    await withIndex(() => {
      currentIndex().channels[id] = ch;
      persistIndex();
    });
    writeState(id, { seq: 0 });
    return publicChannel(ch);
  }

  async function addSeat(id, member, actor) {
    const ch = getChannel(id);
    if (!ch) fail("no_channel", `no channel ${id}`);
    if (actor != null && actor !== ch.created_by) fail("not_owner", "owner only");
    const mid = member && member.member_id;
    if (!mid) throw new Error("member_id required");
    if (ch.members[mid]) fail("already_member", `${mid} already a member`);
    const label = String(member.label == null ? "" : member.label).trim() || mid;
    const clash = Object.values(ch.members).find(
      (m) => String(m.label || "").toLowerCase() === label.toLowerCase(),
    );
    if (clash) fail("label_taken", `label "${label}" is already used by ${clash.member_id}`);
    const ts = now();
    ch.members[mid] = seat(mid, label, member.kind || "session", ts, readState(id).seq);
    persistIndex();
    return publicChannel(ch);
  }

  async function join(id, member = {}) {
    await ready;
    return withIndex(() => addSeat(id, member));
  }

  async function addMember(id, member = {}, actor) {
    await ready;
    return withIndex(() => addSeat(id, member, actor));
  }

  async function leave(id, memberId) {
    await ready;
    return withIndex(() => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      if (!ch.members[memberId]) fail("no_member", `${memberId} not a member`);
      delete ch.members[memberId];
      persistIndex();
      return publicChannel(ch);
    });
  }

  async function removeMember(id, memberId, opts) {
    await ready;
    const actor = typeof opts === "string" ? opts : opts && opts.actor;
    return withIndex(() => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      if (actor != null && (ch.created_by !== actor || actor === memberId)) {
        fail("not_owner", "owner only, and cannot remove self");
      }
      if (!ch.members[memberId]) fail("no_member", `${memberId} not a member`);
      delete ch.members[memberId];
      persistIndex();
      return publicChannel(ch);
    });
  }

  async function archive(id, actor) {
    await ready;
    return withIndex(() => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      if (actor != null && ch.created_by !== actor) fail("not_owner", "owner only");
      ch.archived = true;
      persistIndex();
      return publicChannel(ch);
    });
  }

  async function post(
    id,
    { from, author, text, mentions = [], reply_to = null, reply_to_seq = null, client_key = null } = {},
  ) {
    await ready;
    return withChannel(id, async () => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      const seatRow = from != null ? ch.members[from] : null;
      if (!seatRow) fail("no_member", `${from} not a member`);
      const seq = readState(id).seq + 1;
      const msg = {
        id: newMessageId(seq),
        channel_id: id,
        seq,
        from,
        author: author == null || author === "" ? seatRow.label : String(author),
        text: text == null ? "" : String(text),
        ts: now(),
        mentions: Array.isArray(mentions) ? mentions.slice() : [],
        reply_to: reply_to || null,
        reply_to_seq: reply_to && reply_to_seq != null ? Number(reply_to_seq) || null : null,
        client_key: client_key == null || client_key === "" ? null : String(client_key),
      };
      // state/<id>.json is authoritative for seq, so a post only appends and
      // bumps the in-memory index; the index.json write is deferred.
      appendMessage(id, msg);
      writeState(id, { seq });
      const c = currentIndex().channels[id];
      if (c) {
        c.seq = seq;
        if (c.members[from]) c.members[from].last_seen_ms = msg.ts;
        writeIndex();
      }
      return clone(msg);
    });
  }

  // Never mutates a seat cursor. Returns one page after `since`.
  async function read(id, { since = 0, limit = 50 } = {}) {
    await ready;
    const ch = getChannel(id);
    if (!ch) fail("no_channel", `no channel ${id}`);
    const from = Math.max(0, Number(since) || 0);
    const cap = Math.min(Math.max(Number(limit) || 50, 1), 200);
    const after = messageCache(id).rows.filter((m) => m.seq > from);
    const page = after.slice(0, cap);
    return {
      messages: page.map(clone),
      hasMore: after.length > page.length,
      nextSeq: page.length ? page[page.length - 1].seq : from,
    };
  }

  // Scan the channel jsonl from the tail for a message id, bounded to the most
  // recent 500 lines. Used to resolve reply_to against the file itself, not a
  // cached or paginated view.
  const REPLY_SCAN_LINES = 500;
  function readTailMessages(id, maxLines) {
    let raw;
    try {
      raw = fs.readFileSync(messagesPath(id), "utf8");
    } catch {
      return [];
    }
    const lines = raw.split("\n");
    const out = [];
    for (let i = lines.length - 1; i >= 0 && out.length < maxLines; i--) {
      const text = lines[i].trim();
      if (!text) continue;
      try {
        out.push(JSON.parse(text));
      } catch {
        /* skip a torn trailing line */
      }
    }
    return out;
  }

  async function findMessage(id, messageId) {
    await ready;
    if (!getChannel(id)) fail("no_channel", `no channel ${id}`);
    if (messageId == null) return null;
    const want = String(messageId);
    for (const m of readTailMessages(id, REPLY_SCAN_LINES)) {
      if (m && m.id != null && String(m.id) === want) return clone(m);
    }
    return null;
  }

  // One message by id, for reply_to rendering, without a full jsonl parse on
  // every call: the per-channel lookup is cached until the file changes.
  async function getMessage(id, messageId) {
    await ready;
    if (!getChannel(id)) fail("no_channel", `no channel ${id}`);
    if (messageId == null) return null;
    const row = messageCache(id).byId.get(String(messageId));
    return row ? clone(row) : null;
  }

  // Outbox dedupe: the first message that carried `key`, or null.
  async function getByClientKey(id, key) {
    await ready;
    if (!getChannel(id)) fail("no_channel", `no channel ${id}`);
    if (key == null || key === "") return null;
    const row = messageCache(id).byKey.get(String(key));
    return row ? clone(row) : null;
  }

  // Clamp to [current, channel.seq]: never regresses, never runs past the tail.
  async function markRead(id, memberId, seq) {
    await ready;
    return withIndex(() => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      const row = ch.members[memberId];
      if (!row) fail("no_member", `${memberId} not a member`);
      const maxSeq = readState(id).seq;
      const target = Math.min(Math.max(0, Number(seq) || 0), maxSeq);
      const current = Number(row.last_read_seq) || 0;
      // No-op when the cursor does not advance: no write, no flush.
      if (target <= current) return current;
      row.last_read_seq = target;
      row.last_seen_ms = now();
      persistIndex();
      return row.last_read_seq;
    });
  }

  // Record the highest message seq already nudged for this seat. Monotonic:
  // a stale tick can never reopen an already-nudged message.
  async function markNudge(id, memberId, seq) {
    await ready;
    return withIndex(() => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      const row = ch.members[memberId];
      if (!row) fail("no_member", `${memberId} not a member`);
      const value = Math.max(Number(row.last_nudge_seq) || 0, Math.max(0, Number(seq) || 0));
      if (value !== row.last_nudge_seq) {
        row.last_nudge_seq = value;
        persistIndex();
      }
      return value;
    });
  }

  async function touch(id, memberId) {
    await ready;
    return withIndex(() => {
      const ch = getChannel(id);
      if (!ch) fail("no_channel", `no channel ${id}`);
      const row = ch.members[memberId];
      if (!row) fail("no_member", `${memberId} not a member`);
      row.last_seen_ms = now();
      persistIndex();
      return row.last_seen_ms;
    });
  }

  const api = {
    dir: root,
    init,
    list,
    get,
    create,
    join,
    addMember,
    leave,
    removeMember,
    archive,
    post,
    read,
    findMessage,
    getMessage,
    getByClientKey,
    markRead,
    markNudge,
    touch,
    close,
    // Exposed for outbox wiring / tests: filesystem locations.
    indexPath,
    messagesPath,
    outboxDir: () => path.join(root, "outbox"),
    readMessages,
    readState,
  };

  return api;
}
