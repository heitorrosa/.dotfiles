// Second-tier nudge: a mention that stays unread for afterMs triggers one extra
// wake, exactly once per message (seat.last_nudge_seq remembers the last one).

const MAX_SCAN = 200;

export function createNudge({ store, wakeSynthetic, log = () => {}, now = Date.now, afterMs = 600000, minIntervalMs = 30000 } = {}) {
  let lastRun = null;
  async function tick() {
    const t = now();
    if (lastRun !== null && t - lastRun < minIntervalMs) return;
    lastRun = t;
    const channels = await store.list();
    const cutoff = now() - afterMs;
    const minutes = Math.round(afterMs / 60000);
    for (const ch of channels) {
      const members = ch.members || {};
      for (const memberId of Object.keys(members)) {
        if (!memberId.startsWith("ses_")) continue;
        const seat = members[memberId];
        const since = Number(seat.last_read_seq) || 0;
        if ((Number(ch.seq) || 0) - since <= 0) continue;
        const { messages } = await store.read(ch.id, { since, limit: MAX_SCAN });
        const lastNudge = Number(seat.last_nudge_seq) || 0;
        let newest = null;
        for (const m of messages) {
          if (!Array.isArray(m.mentions) || !m.mentions.includes(memberId)) continue;
          if (!(m.ts <= cutoff) || !(m.seq > lastNudge)) continue;
          newest = m; // rows are seq-ordered, so the last match is the newest
        }
        if (!newest) continue;
        try {
          await wakeSynthetic(
            [memberId],
            `[channels] mention from ${newest.author} in #${ch.name} is still unread after ${minutes} min. channel_read.`,
          );
        } catch (e) {
          log(`channels: nudge wake failed ${String((e && e.message) || e)}`);
        }
        await store.markNudge(ch.id, memberId, newest.seq);
      }
    }
  }

  return { tick };
}
