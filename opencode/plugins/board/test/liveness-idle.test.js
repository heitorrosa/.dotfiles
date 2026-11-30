// The idle transition must fire for subagents, whose completion arrives as
// session.status(idle) or session.execution.<outcome>, not session.idle.
import assert from "node:assert/strict";
import fs from "node:fs";
import { createLiveness } from "../src/liveness/index.js";

// ingest: session.status idle marks the lane idle (data.status.type path)
{
  let clock = 1000;
  const liveness = createLiveness({ now: () => clock });
  liveness.ingest({ type: "session.status", data: { sessionID: "ses_a", status: { type: "idle" } } });
  assert.equal(liveness.snapshot("ses_a").idleAt, 1000);
}

// ingest: properties.status.type path, and non-idle statuses are ignored
{
  let clock = 1000;
  const liveness = createLiveness({ now: () => clock });
  liveness.ingest({ type: "session.status", properties: { sessionID: "ses_b", status: { type: "active" } } });
  assert.equal(liveness.snapshot("ses_b").idleAt, 0);
  clock = 2000;
  liveness.ingest({ type: "session.status", properties: { sessionID: "ses_b", status: { type: "idle" } } });
  assert.equal(liveness.snapshot("ses_b").idleAt, 2000);
  clock = 3000;
  liveness.ingest({ type: "session.idle", properties: { sessionID: "ses_b" } });
  assert.equal(liveness.snapshot("ses_b").idleAt, 3000);
}

// index.js: the terminal events must reach onSessionIdle
const indexSource = fs.readFileSync(new URL("../src/index.js", import.meta.url), "utf8");
assert.match(indexSource, /type === "session\.status" && statusType === "idle"/);
assert.match(indexSource, /data\.status\.type/);
for (const outcome of ["succeeded", "failed", "interrupted"]) {
  assert.match(indexSource, new RegExp(`type === "session\\.execution\\.${outcome}"`), outcome);
}

console.log("liveness idle triggers: 3 ingest cases, 5 trigger assertions pass");
