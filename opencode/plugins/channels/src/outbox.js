// Outbox poller: the GUI cannot call tools, so it drops <key>.json records in
// outbox/ and the server posts them on behalf of the human "user" seat. One
// record posts at most once, even across restarts and concurrent ticks.
// Chat: {key, channel_id, from:"user", text, mentions:[], reply_to:null, ts}
// Read receipts go to CHANNELS_DIR/outbox-read/ instead, which accepts ONLY
// {key, op:"read", channel_id, from:"user", seq?} so a stale poller that treats
// outbox/ records as chat can never turn a mark-read into an empty post.

import fs from "node:fs";
import path from "node:path";

import {
  resolveMentions,
  wakeTargets,
  unreadSummary,
  nudgeTargets,
  nudgeText,
} from "./tools.js";
import { formatWake } from "./wake.js";

// @label and @all tokens written in message text, not via the GUI mention list.
const TEXT_MENTION = /@[\w.-]+(?:#[0-9a-f]{4})?/g;

// Keep the durable key set bounded; 1000 recent keys is plenty to dedupe.
const MAX_KEYS = 1000;

// One poller per process, keyed by outbox dir, so a later plugin setup cannot
// dispose the interval that an earlier setup started. Lives on globalThis
// because setup may be imported into more than one module scope.
const SINGLETON_KEY = "__opencode_channels_outbox_singletons";

function registry() {
  let r = globalThis[SINGLETON_KEY];
  if (!(r instanceof Map)) {
    r = new Map();
    globalThis[SINGLETON_KEY] = r;
  }
  return r;
}

function appendLog(file, line) {
  if (!file) return;
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.appendFileSync(file, `${new Date().toISOString()} ${line}\n`);
  } catch {
    /* logging must never break a tick */
  }
}

function unlink(p) {
  try {
    fs.rmSync(p, { force: true });
  } catch {
    /* ignore: a leftover file is retried harmlessly thanks to the key set */
  }
}

function loadKeys(file) {
  try {
    const arr = JSON.parse(fs.readFileSync(file, "utf8"));
    return new Set(Array.isArray(arr) ? arr.map(String) : []);
  } catch {
    return new Set();
  }
}

function saveKeys(file, seen) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const arr = [...seen].slice(-MAX_KEYS);
  fs.writeFileSync(file, JSON.stringify(arr));
}

export function startOutbox({
  store,
  dir,
  readDir = path.join(path.dirname(dir), "outbox-read"),
  log = () => {},
  intervalMs = 500,
  logFile = null,
  wake = null,
  nudge = null,
  config = {},
} = {}) {
  const keyFile = path.join(dir, ".processed");
  function fail(msg) {
    log(msg);
    appendLog(logFile, msg);
  }
  const seen = loadKeys(keyFile);
  const inFlight = new Set();
  let stopped = false;
  let timer = null;
  // Serialize ticks: a second tick waits for the first, by which point the
  // processed files are already unlinked and the key set updated.
  let chain = Promise.resolve();

  // Resolve a GUI record to ids. The explicit list is authoritative; when it is
  // empty, scan @label / @all tokens out of the text. Unknown or ambiguous
  // entries are logged and skipped so a typo can never block the post.
  function resolveFor(channel, rec, key) {
    const out = { explicit: [], all: false };
    if (!channel || !channel.members) return out;
    const add = (r) => {
      for (const id of r.explicit) if (!out.explicit.includes(id)) out.explicit.push(id);
      if (r.all) out.all = true;
    };
    const listed = Array.isArray(rec.mentions) ? rec.mentions : [];
    if (listed.length) {
      try {
        add(resolveMentions(channel, listed, "user"));
      } catch (e) {
        fail(`outbox: mention ignored ${String((e && e.message) || e)} key=${key}`);
      }
      return out;
    }
    const text = String(rec.text == null ? "" : rec.text);
    for (const token of text.match(TEXT_MENTION) || []) {
      try {
        add(resolveMentions(channel, [token], "user"));
      } catch {
        /* stray @word: ignore it, never block the post */
      }
    }
    return out;
  }

  async function processFile(sourceDir, file, readOnly = false) {
    const p = path.join(sourceDir, file);
    let rec;
    try {
      rec = JSON.parse(fs.readFileSync(p, "utf8"));
    } catch {
      return; // half-written by the GUI; retry on the next poll
    }
    const key = rec && rec.key != null && String(rec.key).trim() ? String(rec.key) : file.replace(/\.json$/, "");
    if (seen.has(key) || inFlight.has(key)) {
      unlink(p);
      return;
    }
    if (!rec || typeof rec !== "object" || rec.from !== "user") {
      fail(`outbox: rejected record (from must be "user") ${file}`);
      unlink(p);
      return;
    }
    const channelId = rec.channel_id != null ? String(rec.channel_id) : "";
    if (!channelId) {
      fail(`outbox: rejected record (missing channel_id) ${file}`);
      unlink(p);
      return;
    }

    // Absent op is a legacy chat record; unknown ops are dropped, never posted.
    const op = rec.op == null ? "chat" : String(rec.op);

    // outbox-read/ accepts read receipts only. Anything else is dropped and
    // logged there, so a chat record misplaced there can never post or empty.
    if (readOnly && op !== "read") {
      fail(`outbox: dropped non-read record in outbox-read (op "${op}") ${file}`);
      unlink(p);
      return;
    }

    if (op !== "chat" && op !== "read") {
      fail(`outbox: rejected record (unknown op "${op}") ${file}`);
      unlink(p);
      return;
    }

    // An empty chat record is never posted: a stale GUI could otherwise feed a
    // markRead->outbox->empty-post loop. Drop it before store.post.
    if (op === "chat" && !String(rec.text ?? "").trim()) {
      fail(`outbox: empty chat dropped key=${key}`);
      unlink(p);
      return;
    }

    inFlight.add(key);
    try {
      if (op === "read") {
        // Advance the user cursor to rec.seq, or the channel tail when absent.
        let seq = rec.seq != null ? Number(rec.seq) : NaN;
        if (!Number.isFinite(seq)) {
          const ch = await store.get(channelId);
          seq = ch && Number(ch.seq);
        }
        await store.markRead(channelId, "user", seq);
      } else {
        let author = "user";
        let channel = null;
        try {
          channel = await store.get(channelId);
          const seat = channel && channel.members && channel.members.user;
          if (seat && seat.label) author = seat.label;
        } catch {
          /* unknown channel surfaces from post(); label stays "user" */
        }
        const resolved = resolveFor(channel, rec, key);
        const replyTo = rec.reply_to || null;
        let parentAuthor = null;
        let parentKind = null;
        if (replyTo && channel) {
          try {
            const all = await store.read(channelId, { since: 0, limit: Number.MAX_SAFE_INTEGER });
            const parent = all.messages.find((m) => m.id === replyTo);
            if (parent) {
              parentAuthor = parent.from;
              const ps = channel.members[parentAuthor];
              parentKind = ps ? ps.kind : parentAuthor === "user" ? "user" : "session";
            }
          } catch {
            /* no parent means no reply wake */
          }
        }
        await store.post(channelId, {
          from: "user",
          author,
          text: rec.text == null ? "" : String(rec.text),
          mentions: resolved.explicit,
          reply_to: replyTo,
          client_key: key,
        });
        // A GUI post wakes its resolved targets, exactly like channel_post. The
        // server tools path never reaches this poller, so tool posts never wake.
        const targets = wakeTargets(resolved, parentAuthor, parentKind, "user");
        if (typeof wake === "function" && targets.length) {
          for (const id of targets) {
            if (!String(id).startsWith("ses_")) continue;
            try {
              const aggregate = await unreadSummary(store, id);
              if (aggregate.total > 0) await wake([id], formatWake(aggregate));
            } catch (e) {
              fail(`outbox: wake failed ${String((e && e.message) || e)} key=${key}`);
            }
          }
        }
        // Passive reminder to every other session seat, except members the
        // message already mentions. Prompt/steer so an idle agent starts a
        // turn (no reply required); shares the wake floor.
        const nudged = nudgeTargets(channel, resolved.explicit, "user");
        if (nudged.length && typeof wake === "function") {
          try {
            await wake(nudged, nudgeText(channel.name, author));
          } catch (e) {
            fail(`outbox: nudge failed ${String((e && e.message) || e)} key=${key}`);
          }
        }
      }
      seen.add(key);
      try {
        saveKeys(keyFile, seen);
      } catch (e) {
        fail(`outbox: key persist failed ${String((e && e.message) || e)}`);
      }
      unlink(p);
    } catch (e) {
      // Leave the file so a transient failure (e.g. lock) retries next poll.
      fail(`outbox: post failed ${String((e && e.message) || e)} ${file}`);
    } finally {
      inFlight.delete(key);
    }
  }

  function listJson(d) {
    try {
      return fs.readdirSync(d).filter((f) => f.endsWith(".json"));
    } catch {
      return null; // dir not created yet
    }
  }

  async function runOnce() {
    if (stopped) return;
    const chatFiles = listJson(dir);
    if (chatFiles) for (const file of chatFiles) await processFile(dir, file, false);
    if (readDir && readDir !== dir) {
      const readFiles = listJson(readDir);
      if (readFiles) for (const file of readFiles) await processFile(readDir, file, true);
    }
  }

  function tick() {
    const run = chain.then(runOnce).then(async () => {
      if (!nudge || typeof nudge.tick !== "function") return;
      try {
        await nudge.tick();
      } catch (e) {
        fail(`outbox: nudge failed ${String((e && e.message) || e)}`);
      }
    });
    chain = run.then(
      () => {},
      () => {},
    );
    return run.catch((e) => fail(`outbox: tick error ${String((e && e.message) || e)}`));
  }

  if (intervalMs > 0) {
    timer = setInterval(() => void tick(), intervalMs);
    if (typeof timer.unref === "function") timer.unref();
  }
  if (logFile) appendLog(logFile, `outbox: poller started dir=${dir} readDir=${readDir} every=${intervalMs}ms`);

  function stop() {
    if (stopped) return;
    stopped = true;
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  return { stop, tick };
}

// Process-wide singleton poller. A plugin reload (setup runs again) must run the
// NEW code, so each call stops any existing instance before starting a fresh
// one; a duplicate setup still leaves exactly one running poller.
export function startOutboxSingleton(opts = {}) {
  const reg = registry();
  const prev = reg.get(opts.dir);
  if (prev) prev.stop();
  const inner = startOutbox(opts);
  const inst = {
    stop() {
      inner.stop();
    },
    tick() {
      return inner.tick();
    },
    _inner: inner,
  };
  reg.set(opts.dir, inst);
  return inst;
}

// Test-only: tear a singleton down so the next startOutboxSingleton rebuilds it.
export function resetOutboxSingleton(dir) {
  const reg = registry();
  const inst = reg.get(dir);
  if (!inst) return;
  inst._inner.stop();
  reg.delete(dir);
}
