import test from "node:test";
import assert from "node:assert/strict";
import {
  existsSync,
  mkdtempSync,
  readFileSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { createWake } from "../src/wake.js";

// Isolated log file so tests never touch the real wake.log.
function tmpLog() {
  return join(mkdtempSync(join(tmpdir(), "wake-")), "wake.log");
}

// Fake ctx.session recording every prompt() call.
function fakeCtx() {
  const calls = [];
  return {
    calls,
    session: {
      async prompt(arg) {
        calls.push(arg);
      },
    },
  };
}

const delivered = (id) => [{ sessionID: id, ok: true, reason: "delivered" }];
const floored = (id) => [{ sessionID: id, ok: false, reason: "floored" }];

test("temp logPath leaves the real wake.log untouched", async () => {
  const realLog =
    "C:/Users/Administrator/.local/share/opencode/channels/wake.log";
  const size = () => (existsSync(realLog) ? statSync(realLog).size : 0);
  const before = size();

  const ctx = fakeCtx();
  const logPath = tmpLog();
  const wake = createWake({ ctx, logPath });
  await wake.wake(["ses_probe"], "hi");

  assert.equal(size(), before);
  // the attempt really landed in the temp log, not nowhere
  assert.equal(readFileSync(logPath, "utf8").trim().split("\n").length, 1);
});

test("deliver passes flat text and steer delivery first", async () => {
  const ctx = fakeCtx();
  const wake = createWake({ ctx, logPath: tmpLog() });
  const res = await wake.wake(["ses_aaa"], "[channels] 2 unread");

  assert.deepEqual(res, delivered("ses_aaa"));
  assert.equal(ctx.calls.length, 1);
  assert.equal(ctx.calls[0].sessionID, "ses_aaa");
  assert.equal(ctx.calls[0].text, "[channels] 2 unread");
  assert.equal(ctx.calls[0].delivery, "steer");
  // nested prompt shape must not be used when the flat one succeeds
  assert.equal("prompt" in ctx.calls[0], false);
});

test("appends one JSON line per attempt", async () => {
  const ctx = fakeCtx();
  const logPath = tmpLog();
  const wake = createWake({ ctx, logPath, now: () => 1234 });
  await wake.wake(["ses_aaa"], "hi");

  const lines = readFileSync(logPath, "utf8").trim().split("\n");
  assert.equal(lines.length, 1);
  assert.deepEqual(JSON.parse(lines[0]), {
    t: 1234,
    sessionID: "ses_aaa",
    ok: true,
    delivery: "steer",
  });
});

test("second wake inside the 60s floor is suppressed", async () => {
  const ctx = fakeCtx();
  let clock = 1_000_000;
  const wake = createWake({
    ctx,
    floorMs: 60000,
    now: () => clock,
    logPath: tmpLog(),
  });

  assert.deepEqual(await wake.wake(["ses_aaa"], "one"), delivered("ses_aaa"));
  clock += 30_000;
  assert.deepEqual(await wake.wake(["ses_aaa"], "two"), floored("ses_aaa"));
  assert.equal(ctx.calls.length, 1);

  clock += 30_000; // total 60s elapsed -> floor cleared
  assert.deepEqual(await wake.wake(["ses_aaa"], "three"), delivered("ses_aaa"));
  assert.equal(ctx.calls.length, 2);
});

test("floor survives across createWake instances sharing a state file", async () => {
  const ctx = fakeCtx();
  const dir = mkdtempSync(join(tmpdir(), "wake-"));
  const statePath = join(dir, "wake-state.json");
  const logPath = join(dir, "wake.log");
  let clock = 1000;

  const first = createWake({ ctx, floorMs: 60000, now: () => clock, logPath, statePath });
  assert.deepEqual(await first.wake(["ses_x"], "a"), delivered("ses_x"));

  // A fresh instance (simulating a restart) reads the persisted floor.
  const second = createWake({ ctx, floorMs: 60000, now: () => clock, logPath, statePath });
  assert.deepEqual(await second.wake(["ses_x"], "b"), floored("ses_x"));
  assert.equal(ctx.calls.length, 1);

  clock += 60000;
  assert.deepEqual(await second.wake(["ses_x"], "c"), delivered("ses_x"));
  assert.equal(ctx.calls.length, 2);

  const stored = JSON.parse(readFileSync(statePath, "utf8"));
  assert.equal(stored.last.ses_x, 61000);
});

test("corrupt state file is tolerated", async () => {
  const dir = mkdtempSync(join(tmpdir(), "wake-"));
  const statePath = join(dir, "wake-state.json");
  writeFileSync(statePath, "{not valid json");
  const ctx = fakeCtx();
  const wake = createWake({
    ctx,
    floorMs: 60000,
    now: () => 5000,
    logPath: join(dir, "wake.log"),
    statePath,
  });

  assert.deepEqual(await wake.wake(["ses_c"], "a"), delivered("ses_c"));
  assert.equal(ctx.calls.length, 1);
});

test("failed and no_api reasons", async () => {
  const failing = createWake({
    ctx: {
      session: {
        async prompt() {
          throw new Error("boom");
        },
      },
    },
    floorMs: 0,
    now: () => 0,
    logPath: tmpLog(),
  });
  assert.deepEqual(await failing.wake(["ses_f"], "x"), [
    { sessionID: "ses_f", ok: false, reason: "failed" },
  ]);

  const noApi = createWake({ ctx: {}, floorMs: 0, now: () => 0, logPath: tmpLog() });
  assert.deepEqual(await noApi.wake(["ses_n"], "x"), [
    { sessionID: "ses_n", ok: false, reason: "no_api" },
  ]);
});

test("non-ses ids are skipped; duplicates collapse", async () => {
  const ctx = fakeCtx();
  const wake = createWake({ ctx, logPath: tmpLog() });
  const res = await wake.wake(["user", "mem_1", "ses_ok", "ses_ok"], "hi");

  assert.deepEqual(res, [
    { sessionID: "user", ok: false, reason: "skipped" },
    { sessionID: "mem_1", ok: false, reason: "skipped" },
    { sessionID: "ses_ok", ok: true, reason: "delivered" },
    { sessionID: "ses_ok", ok: false, reason: "skipped" },
  ]);
  assert.equal(ctx.calls.length, 1);
  assert.equal(ctx.calls[0].sessionID, "ses_ok");
});

test("falls back to synthetic when prompt throws", async () => {
  const synCalls = [];
  const ctx = {
    session: {
      async prompt() {
        throw new Error("boom");
      },
      async synthetic(arg) {
        synCalls.push(arg);
      },
    },
  };
  const wake = createWake({ ctx, logPath: tmpLog() });
  const res = await wake.wake(["ses_aaa"], "hi");

  assert.deepEqual(res, delivered("ses_aaa"));
  assert.deepEqual(synCalls, [{ sessionID: "ses_aaa", text: "hi" }]);
});

test("flat text is tried first; synthetic is never reached", async () => {
  const logPath = tmpLog();
  const calls = [];
  const synCalls = [];
  const ctx = {
    session: {
      async prompt(arg) {
        calls.push(arg);
        // the host rejects the nested shape, accepts the flat one
        if (arg.prompt) throw new Error('Missing key at ["text"]');
      },
      async synthetic(arg) {
        synCalls.push(arg);
      },
    },
  };
  const wake = createWake({ ctx, logPath });
  const res = await wake.wake(["ses_flat"], "hi");

  assert.deepEqual(res, delivered("ses_flat"));
  assert.equal(calls.length, 1);
  assert.equal(calls[0].text, "hi");
  assert.equal("prompt" in calls[0], false);
  assert.equal(synCalls.length, 0);

  const rows = readFileSync(logPath, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].ok, true);
});

test("nested prompt is the second try when the flat shape fails", async () => {
  const logPath = tmpLog();
  const calls = [];
  const ctx = {
    session: {
      async prompt(arg) {
        calls.push(arg);
        if ("text" in arg) throw new Error('Missing key at ["prompt"]');
      },
    },
  };
  const wake = createWake({ ctx, logPath });
  const res = await wake.wake(["ses_nested"], "hi");

  assert.deepEqual(res, delivered("ses_nested"));
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[1].prompt, { text: "hi" });

  const rows = readFileSync(logPath, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(rows.filter((r) => r.ok).length, 1);
});

test("wakeSynthetic makes exactly one synthetic call and never prompts", async () => {
  const logPath = tmpLog();
  const promptCalls = [];
  const synCalls = [];
  const ctx = {
    session: {
      async prompt(arg) {
        promptCalls.push(arg);
      },
      async synthetic(arg) {
        synCalls.push(arg);
      },
    },
  };
  const wake = createWake({ ctx, logPath });
  const res = await wake.wakeSynthetic(["ses_syn"], "[channels] nudge");

  assert.deepEqual(res, delivered("ses_syn"));
  assert.equal(promptCalls.length, 0);
  assert.deepEqual(synCalls, [{ sessionID: "ses_syn", text: "[channels] nudge" }]);

  const rows = readFileSync(logPath, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].delivery, "synthetic");
  assert.equal(rows[0].ok, true);
});

test("wakeSynthetic shares the floor and reports floored", async () => {
  const synCalls = [];
  const ctx = { session: { async synthetic(arg) { synCalls.push(arg); } } };
  let clock = 1_000_000;
  const wake = createWake({ ctx, floorMs: 60000, now: () => clock, logPath: tmpLog() });

  assert.deepEqual(await wake.wakeSynthetic(["ses_f"], "one"), delivered("ses_f"));
  clock += 30_000;
  assert.deepEqual(await wake.wakeSynthetic(["ses_f"], "two"), floored("ses_f"));
  assert.equal(synCalls.length, 1);
});

test("wakeSynthetic is failed (not prompt fallback) when synthetic is unavailable", async () => {
  const ctx = fakeCtx(); // has prompt, no synthetic
  const wake = createWake({ ctx, floorMs: 0, now: () => 0, logPath: tmpLog() });
  const res = await wake.wakeSynthetic(["ses_x"], "hi");

  assert.deepEqual(res, [{ sessionID: "ses_x", ok: false, reason: "failed" }]);
  assert.equal(ctx.calls.length, 0);
});
