// Mention gate: a direct @mention arms a hard block on the target session.
// Until channel_read advances last_read_seq past the mention, every
// non-channel tool call is refused. Reading a channel with unread mentions
// also arms a one-shot ack: the next non-channel tool is refused until the
// session posts a short update with channel_post. Pure Node — store is injected.

const SCAN_LIMIT = 200;
const BREAKER_MAX = 3;
const ACK_TTL_MS = 15 * 60 * 1000;
const blockStreak = new Map(); // module-level per-session consecutive-block count
const ackPending = new Map(); // sessionID -> { channelId, name, at }

const CHANNEL_TOOLS = new Set([
  "channel_read", "channel_list", "channel_join", "channel_leave",
  "channel_create", "channel_invite", "channel_kick", "channel_post",
]);

function lastSegment(tool) {
  return String(tool || "").split(/\.|__/).pop();
}

function isChannelTool(tool) {
  if (!tool) return false;
  return CHANNEL_TOOLS.has(lastSegment(tool));
}

function isCodeModeChannel(event) {
  if (!event || event.tool !== "execute") return false;
  try {
    return JSON.stringify(event.input ?? event.codemode ?? "").includes("channel_");
  } catch {
    return false;
  }
}

function countMentions(messages, sessionID) {
  let count = 0;
  for (const msg of messages || []) {
    if (!msg || msg.from === sessionID) continue;
    if (Array.isArray(msg.mentions) && msg.mentions.includes(sessionID)) count += 1;
  }
  return count;
}

export function createMentionGate({ store, log, config, now } = {}) {
  const logf = typeof log === "function" ? log : () => {};
  const nowFn = typeof now === "function" ? now : Date.now;
  if (!store) throw new Error("createMentionGate: store is required");
  const ackOn = !(config && config.mention_ack === false);

  function armAck(sessionID, channel, nowMs) {
    ackPending.set(String(sessionID), {
      channelId: channel && channel.id,
      name: channel && channel.name,
      at: Number.isFinite(nowMs) ? nowMs : nowFn(),
    });
  }

  function clearAck(sessionID) {
    ackPending.delete(String(sessionID));
  }

  function breaker(sid, verdict) {
    const streak = (blockStreak.get(sid) || 0) + 1;
    if (streak > BREAKER_MAX) {
      blockStreak.delete(sid);
      logf("mention gate breaker: passing one call");
      return undefined;
    }
    blockStreak.set(sid, streak);
    return verdict;
  }

  // First channel where sid has unread messages that mention them.
  async function firstUnreadMention(sid) {
    for (const ch of await store.list(sid)) {
      if (!ch || !ch.members) continue;
      const seat = ch.members[sid];
      if (!seat) continue;
      const since = Number(seat.last_read_seq) || 0;
      if (Number(ch.seq) <= since) continue;

      const page = await store.read(ch.id, { since, limit: SCAN_LIMIT });
      const count = countMentions(page && page.messages, sid);
      if (count > 0) return { channel: ch, count };
    }
    return null;
  }

  async function beforeTool(event) {
    const sid = String((event && event.sessionID) || "");
    if (!sid || sid === "user") return undefined;

    const tool = event && event.tool;
    const last = lastSegment(tool);
    const channelTool = isChannelTool(tool) || isCodeModeChannel(event);

    const pending = ackPending.get(sid);
    if (pending && nowFn() - pending.at >= ACK_TTL_MS) {
      ackPending.delete(sid);
    } else if (pending && ackOn && !channelTool) {
      return breaker(sid, {
        block: true,
        content:
          "[channels] ACK REQUIRED: post a one-line update in #" +
          pending.name +
          " with channel_post before using other tools.",
      });
    }

    if (last === "channel_post") {
      clearAck(sid);
      return undefined;
    }

    if (last === "channel_read") {
      if (ackOn) {
        try {
          const hit = await firstUnreadMention(sid);
          if (hit) armAck(sid, hit.channel);
        } catch (e) {
          logf("channels ack arm failed", String((e && e.message) || e));
        }
      }
      return undefined;
    }

    if (channelTool) return undefined;

    let blockVerdict;
    try {
      const hit = await firstUnreadMention(sid);
      if (hit) {
        blockVerdict = {
          block: true,
          content:
            "[channels] MENTION GATE: " +
            hit.count +
            " unread mention(s) in #" +
            hit.channel.name +
            ". Call channel_read before using other tools.",
        };
      }
    } catch (e) {
      logf("channels mention gate failed", String((e && e.message) || e));
      blockStreak.delete(sid);
      return undefined;
    }

    if (!blockVerdict) {
      blockStreak.delete(sid);
      return undefined;
    }

    return breaker(sid, blockVerdict);
  }

  function clear() {
    // Stateless: the cursor lives in the store and advances on channel_read.
  }

  function dispose() {
    ackPending.clear();
  }

  return { beforeTool, clear, dispose, armAck, clearAck };
}
