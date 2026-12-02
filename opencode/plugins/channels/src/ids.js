// Identifier helpers. Frozen shapes:
//   newChannelId(now) -> "ch-<8hex>"
//   newMessageId(seq) -> "cm-<seq>-<6hex>"
import crypto from "node:crypto";

function hex(bytes) {
  return crypto.randomBytes(bytes).toString("hex");
}

// `now` is accepted for the frozen signature; the id stays random so two
// channels created in the same millisecond never collide.
export function newChannelId(now) {
  void now;
  return "ch-" + hex(4);
}

export function newMessageId(seq) {
  return `cm-${seq}-${hex(3)}`;
}

// Default seat label: agent name, else the short session id.
export function defaultLabel(memberId, agent) {
  if (agent && String(agent).trim()) return String(agent).trim();
  const s = String(memberId == null ? "" : memberId);
  return s.length > 10 ? s.slice(-8) : s || "session";
}
