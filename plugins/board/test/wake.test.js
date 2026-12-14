// Wake delivery: synthetic first with board metadata, prompt shapes as
// fallback, and the short kind tag derived from the text.
import { test } from "node:test";
import assert from "node:assert/strict";
import { wakeAttempts, wakeKind, deliverWake } from "../src/wake.js";

function recordingApi({ syntheticThrows = false, promptThrows = false } = {}) {
  const calls = [];
  return {
    calls,
    synthetic: async (arg) => {
      calls.push(["synthetic", arg]);
      if (syntheticThrows) throw new Error("synthetic down");
    },
    prompt: async (arg) => {
      calls.push(["prompt", arg]);
      if (promptThrows) throw new Error("prompt down");
    },
  };
}

test("wake: synthetic is preferred and carries resume:true plus board metadata", async () => {
  const api = recordingApi();
  const ok = await deliverWake(api, { sessionID: "ses_1", text: "[board] REVIEW READY t-1" });
  assert.equal(ok, true);
  assert.equal(api.calls.length, 1, "prompt is not tried when synthetic works");
  assert.deepEqual(api.calls[0], [
    "synthetic",
    {
      sessionID: "ses_1",
      text: "[board] REVIEW READY t-1",
      delivery: "queue",
      resume: true,
      metadata: { board: true, kind: "review" },
    },
  ]);
});

test("wake: an explicit kind overrides the derived tag", async () => {
  const api = recordingApi();
  await deliverWake(api, { sessionID: "ses_1", text: "anything", kind: "admission" });
  assert.equal(api.calls[0][1].metadata.kind, "admission");
});

test("wake: prompt flat then nested is the fallback when synthetic throws", async () => {
  const api = recordingApi({ syntheticThrows: true });
  const ok = await deliverWake(api, { sessionID: "ses_2", text: "[board] pending" });
  assert.equal(ok, true);
  assert.deepEqual(
    api.calls.map((c) => c[0]),
    ["synthetic", "prompt"],
  );
  assert.deepEqual(api.calls[1][1], {
    sessionID: "ses_2",
    text: "[board] pending",
    delivery: "queue",
  });
});

test("wake: the nested prompt shape is tried when the flat one throws", async () => {
  const calls = [];
  const api = {
    prompt: async (arg) => {
      calls.push(arg);
      if (!arg.prompt) throw new Error("flat shape refused");
    },
  };
  const ok = await deliverWake(api, { sessionID: "ses_3", text: "go" });
  assert.equal(ok, true);
  assert.deepEqual(calls[1], { sessionID: "ses_3", prompt: { text: "go" }, delivery: "queue" });
});

test("wake: no delivery surface yields false, not a throw", async () => {
  assert.equal(await deliverWake({}, { sessionID: "ses_4", text: "go" }), false);
});

test("wake: kind tags cover the board wake families", () => {
  assert.equal(wakeKind("[board] REVIEW DEBT: 2 task(s)"), "review");
  assert.equal(wakeKind("[board] STALL:idle task=t-1"), "stall");
  assert.equal(wakeKind("[board] 3 pending task(s)"), "pending");
  assert.equal(wakeKind("[board] ADMISSION REFUSED"), "admission");
  assert.equal(wakeKind("[board] direct ASK for your task"), "direct");
});

test("wake: attempts are ordered synthetic, flat prompt, nested prompt", () => {
  const api = recordingApi();
  assert.equal(wakeAttempts(api, { sessionID: "s", text: "x" }).length, 3);
});
