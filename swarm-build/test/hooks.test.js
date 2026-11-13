import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { createAdmission, extractSessionId, parseHeaderLine } from "../src/admission.js";
import { createLiveness } from "../src/liveness.js";
import { renderBoardBlock, renderNudge, renderConversationDigest } from "../src/digest.js";
import { taskMetrics, boardMetrics, formatTable } from "../src/metrics.js";

// ---------------------------------------------------------------- fixtures

function fakeTasks(initial = []) {
  const map = new Map(initial.map((task) => [task.id, task]));
  const calls = [];
  return {
    calls,
    map,
    async get(root, id) {
      return map.get(id) || null;
    },
    async list() {
      return [...map.values()];
    },
    async admit(root, header, caller) {
      const taskId = typeof header === "string" ? (/^\[([A-Za-z0-9_-]+);/.exec(header) || [])[1] : header.taskId;
      calls.push(["admit", root, taskId, caller]);
      const task = map.get(taskId);
      if (!task) return { ok: false, reason: "unknown task" };
      if (task.status !== "ready") return { ok: false, reason: `task is ${task.status}` };
      task.status = "dispatching";
      return { ok: true, task };
    },
    async claim(root, id) {
      const task = map.get(id);
      if (!task) throw new Error("unknown task");
      if (!task.worktree || !task.worktree.path) throw new Error("no worktree");
      calls.push(["claim", id]);
      return task;
    },
    async bindSession(root, id, sessionId) {
      const task = map.get(id);
      if (task) {
        task.session_id = sessionId;
        task.status = "running";
      }
      calls.push(["bindSession", id, sessionId]);
      return task;
    },
    async transition(root, id, status, patch = {}) {
      const task = map.get(id);
      if (task) {
        task.status = status;
        Object.assign(task, patch);
      }
      calls.push(["transition", id, status]);
      return task;
    },
    async release(root, id) {
      const task = map.get(id);
      if (task) task.status = "ready";
      calls.push(["release", id]);
      return task;
    },
    async addPost(root, id, post) {
      calls.push(["addPost", id, post]);
    },
  };
}

function tempCheckout() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "swarm-hooks-"));
  const canonical = path.join(base, "canonical");
  const worktree = path.join(base, "wt-t-1");
  fs.mkdirSync(canonical, { recursive: true });
  fs.mkdirSync(worktree, { recursive: true });
  return { base, canonical, worktree };
}

const BRIEF_REL = ".opencode/swarm/briefs/main/t-1.md";

function admitFixture(overrides = {}) {
  const dirs = tempCheckout();
  fs.mkdirSync(path.join(dirs.canonical, path.dirname(BRIEF_REL)), { recursive: true });
  fs.writeFileSync(path.join(dirs.canonical, BRIEF_REL), "BRIEF BODY\n", "utf8");

  const task = {
    id: "t-1",
    root: "main",
    status: "ready",
    agent: "worker",
    brief: BRIEF_REL,
    deps: [],
    header: "[t-1;wt-t-1]",
    worktree: { id: "wt-t-1", path: dirs.worktree },
    ...overrides.task,
  };
  const tasks = fakeTasks([task]);
  const cache = new Map();
  const admission = createAdmission({
    ctx: {},
    store: {},
    tasks,
    config: { root: "main", canonical_dir: dirs.canonical, ...overrides.config },
    wake: async () => {},
    digestCache: cache,
  });
  return { admission, tasks, task, dirs, cache };
}

function workerEvent(prompt, extra = {}) {
  return {
    tool: "subagent",
    sessionID: "ses_parent",
    input: { agent: "worker", prompt, ...extra },
  };
}

// --------------------------------------------------------------- admission

test("admission refuses a worker prompt without a header", async () => {
  const { admission, tasks } = admitFixture();
  const result = await admission.beforeTool(workerEvent("just do the thing"));
  assert.equal(result.block, true);
  assert.match(result.content, /ADMISSION REFUSED/);
  assert.match(result.content, /header/i);
  assert.equal(tasks.calls.some((call) => call[0] === "admit"), false);
});

test("admission refuses when tasks.admit fails and leaves the task ready", async () => {
  const { admission, task } = admitFixture({ task: { status: "running" } });
  const result = await admission.beforeTool(workerEvent("[t-1;wt-t-1]\nwork"));
  assert.equal(result.block, true);
  assert.match(result.content, /task is running/);
  assert.equal(task.status, "running");
});

test("admission accepts a worker call, copies the brief and rewrites the prompt", async () => {
  const { admission, task, dirs, cache, tasks } = admitFixture();
  const event = workerEvent("[t-1;wt-t-1]\nDo the thing.\nSecond line.");
  const result = await admission.beforeTool(event);
  assert.equal(result, undefined);
  assert.ok(tasks.calls.some((call) => call[0] === "admit" && call[2] === "t-1"));
  assert.ok(tasks.calls.some((call) => call[0] === "claim"));
  assert.ok(event.input.prompt.startsWith("[t-1;wt-t-1]\nBOARD ROOT: main"));
  assert.ok(event.input.prompt.includes(`WORKTREE DIR: ${dirs.worktree}`));
  assert.ok(event.input.prompt.includes("FIRST ACTION: board_task_attach(header=\"[t-1;wt-t-1]\")"));
  assert.ok(event.input.prompt.includes("Protocol: STATUS every 2 tool calls or 2 min"));
  assert.ok(event.input.prompt.endsWith("Do the thing.\nSecond line."));
  assert.equal(task.status, "dispatching");

  const copied = path.join(dirs.worktree, BRIEF_REL);
  assert.equal(fs.readFileSync(copied, "utf8"), "BRIEF BODY\n");
  assert.equal(cache.get("ses_parent").taskId, "t-1");
  assert.equal(cache.get("ses_parent").briefCopied, true);
});

test("admission refusal carries a message for the tool error", async () => {
  const { admission } = admitFixture();
  const result = await admission.beforeTool(workerEvent("no header here"));
  assert.equal(typeof result.content, "string");
  assert.ok(result.content.trim().length > 0);
  assert.match(result.content, /ADMISSION REFUSED: missing or invalid header/);
});

test("admission refuses when the board root cannot be resolved", async () => {
  const { admission, tasks } = admitFixture({ config: { root: null } });
  const result = await admission.beforeTool(workerEvent("[t-1;wt-t-1]\nwork"));
  assert.equal(result.block, true);
  assert.match(result.content, /root not resolved/);
  assert.equal(tasks.calls.some((call) => call[0] === "admit"), false);
});

test("admission refuses any subagent without a header, not just the worker agent", async () => {
  const { admission, tasks } = admitFixture();
  const result = await admission.beforeTool({
    tool: "subagent",
    sessionID: "ses_parent",
    input: { agent: "general", prompt: "just do the thing" },
  });
  assert.equal(result.block, true);
  assert.match(result.content, /ADMISSION REFUSED/);
  assert.equal(tasks.calls.some((call) => call[0] === "admit"), false);
});

test("admission ignores non-subagent tools", async () => {
  const { admission, tasks } = admitFixture();
  const other = await admission.beforeTool({ tool: "board_post", input: { body: "hi" } });
  assert.equal(other, undefined);
  assert.equal(tasks.calls.some((call) => call[0] === "admit"), false);
});

test("admission tolerates a missing brief file", async () => {
  const { admission, dirs } = admitFixture();
  fs.rmSync(path.join(dirs.canonical, BRIEF_REL));
  const event = workerEvent("[t-1;wt-t-1]\nwork");
  const result = await admission.beforeTool(event);
  assert.equal(result, undefined);
  assert.ok(event.input.prompt.includes("BRIEF:"));
});

test("afterTool binds the session id from array content and from a string result", async () => {
  const { admission, task, tasks } = admitFixture({ task: { status: "dispatching" } });
  await admission.afterTool({
    tool: "subagent",
    input: { prompt: "[t-1;wt-t-1]\nwork" },
    status: "completed",
    result: { content: [{ type: "text", text: '{"sessionID":"ses_array1"}' }] },
  });
  assert.equal(task.session_id, "ses_array1");
  assert.equal(task.status, "running");

  const stringFixture = admitFixture({ task: { id: "t-1", status: "dispatching" } });
  await stringFixture.admission.afterTool({
    tool: "subagent",
    input: { prompt: "[t-1;wt-t-1]\nwork" },
    status: "completed",
    result: "subagent started ses_string2 successfully",
  });
  assert.equal(stringFixture.task.session_id, "ses_string2");
  assert.ok(tasks.calls.some((call) => call[0] === "bindSession"));
});

test("extractSessionId handles strings, arrays, objects and garbage", () => {
  assert.equal(extractSessionId("ses_abc123"), "ses_abc123");
  assert.equal(extractSessionId({ sessionID: "ses_obj1" }), "ses_obj1");
  assert.equal(extractSessionId([{ type: "text", text: "id=ses_nested9" }]), "ses_nested9");
  assert.equal(extractSessionId('{"session_id":"ses_json7"}'), "ses_json7");
  assert.equal(extractSessionId({ content: "nothing here" }), null);
  assert.equal(extractSessionId(null), null);
});

test("parseHeaderLine matches the ids contract", () => {
  assert.deepEqual(parseHeaderLine("[t-1;wt-t-1]\nbody"), { ok: true, taskId: "t-1", worktreeId: "wt-t-1", rest: "body" });
  assert.equal(parseHeaderLine("\n  [t-9;wt-t-9]  \nrest").ok, true);
  assert.equal(parseHeaderLine("no header").ok, false);
  assert.equal(parseHeaderLine("[bad/task;wt]\nx").ok, false);
  assert.equal(parseHeaderLine("").ok, false);
});

// ---------------------------------------------------------------- liveness

function livenessFixture({ tasks: initial, config = {} } = {}) {
  let clock = 1_000_000;
  const now = () => clock;
  const advance = (ms) => {
    clock += ms;
  };
  const tasks = fakeTasks(initial || []);
  const nudges = [];
  const live = createLiveness({
    store: {},
    tasks,
    config: { root: "main", ...config },
    wake: async (target, text) => {
      nudges.push({ target, text });
    },
    now,
  });
  return { live, tasks, nudges, advance, now };
}

test("IDLE fires after stall_idle_ms, once per event epoch", async () => {
  const { live, tasks, nudges, advance, now } = livenessFixture({
    tasks: [{ id: "t-1", status: "running", attached: true, started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.execution.started", properties: { sessionID: "ses_1", task_id: "t-1" } });

  advance(89_000);
  assert.deepEqual(await live.tick(), []);

  advance(2_000);
  const first = await live.tick();
  assert.equal(first.length, 1);
  assert.equal(first[0].kind, "IDLE");
  assert.equal(nudges.length, 1);
  assert.match(nudges[0].text, /STALL:IDLE task=t-1/);

  // Same epoch: no duplicate nudge.
  assert.deepEqual(await live.tick(), []);
  assert.equal(nudges.length, 1);
  assert.equal(now(), 1_091_000);
});

test("LOOP fires on 5 consecutive identical tool calls", async () => {
  const { live, nudges, now } = livenessFixture({
    tasks: [{ id: "t-1", status: "running", started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.execution.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  for (let i = 0; i < 5; i += 1) {
    live.ingest({ type: "session.tool.called", properties: { sessionID: "ses_1", task_id: "t-1", tool: "bash" } });
  }
  const out = await live.tick();
  assert.equal(out.length, 1);
  assert.equal(out[0].kind, "LOOP");
  assert.match(nudges[0].text, /tool=bash/);
  assert.ok(now() >= 1_000_000);
});

test("NO_PROGRESS fires after 3 steps without a tool call", async () => {
  const { live } = livenessFixture({
    tasks: [{ id: "t-1", status: "running", started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.execution.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  for (let i = 0; i < 3; i += 1) {
    live.ingest({ type: "session.step.ended", properties: { sessionID: "ses_1", task_id: "t-1" } });
  }
  const out = await live.tick();
  assert.equal(out.length, 1);
  assert.equal(out[0].kind, "NO_PROGRESS");
});

test("UNATTACHED fires at unattached_ms with an old started_at", async () => {
  const { live, advance } = livenessFixture({
    tasks: [{ id: "t-1", status: "dispatching", started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.execution.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  advance(61_000);
  const out = await live.tick();
  const kinds = out.map((payload) => payload.kind);
  assert.ok(kinds.includes("UNATTACHED"), `expected UNATTACHED, got ${kinds.join(",")}`);
});

test("UNREPORTED fires when the board has been silent past stall_board_ms", async () => {
  const { live, tasks, advance } = livenessFixture({
    tasks: [{ id: "t-1", status: "running", started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.idle", properties: { sessionID: "ses_1", task_id: "t-1" } });
  tasks.map.get("t-1").last_post_at = 1_000_000;
  advance(301_000);
  const out = await live.tick();
  assert.equal(out.length, 1);
  assert.equal(out[0].kind, "UNREPORTED");
});

test("nudge rate limit: one per lane per 60s, then status stalls after 3", async () => {
  const { live, tasks, nudges, advance } = livenessFixture({
    tasks: [{ id: "t-1", status: "running", started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.execution.started", properties: { sessionID: "ses_1", task_id: "t-1" } });

  advance(90_001);
  assert.equal((await live.tick()).length, 1);

  // New event 10s later: flag may fire again but the rate limit blocks the nudge.
  live.ingest({ type: "session.step.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  advance(10_000);
  assert.equal((await live.tick()).length, 0);
  assert.equal(nudges.length, 1);

  // Past 60s since the last nudge and past stall_idle_ms since the last event.
  advance(82_000);
  assert.equal((await live.tick()).length, 1);
  assert.equal(nudges.length, 2);

  live.ingest({ type: "session.step.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  advance(91_000);
  assert.equal((await live.tick()).length, 1);
  assert.equal(nudges.length, 3);

  // Fourth attempt: max nudges reached, so escalate instead of nudging.
  live.ingest({ type: "session.step.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  advance(91_000);
  assert.equal((await live.tick()).length, 0);
  assert.equal(nudges.length, 3);
  assert.equal(tasks.map.get("t-1").status, "stalled");
  assert.ok(tasks.calls.some((call) => call[0] === "transition" && call[2] === "stalled"));
});

test("seed gives an attached lane a snapshot before any event", () => {
  const { live } = livenessFixture();
  live.seed("ses_new", {
    root: "main",
    taskId: "t-1",
    worktreeId: "wt-t-1",
    attached: true,
    status: "running",
    lastPostAt: 1_000_000,
  });
  const snap = live.snapshot("ses_new");
  assert.equal(snap.taskId, "t-1");
  assert.equal(snap.status, "running");
  assert.equal(snap.attached, true);
  assert.equal(snap.worktreeId, "wt-t-1");
  assert.match(renderBoardBlock(snap), /worktree=wt-t-1/);
});

test("snapshot reports the cached lane state", async () => {
  const { live, advance } = livenessFixture({
    tasks: [{ id: "t-1", status: "running", started_at: 1_000_000, last_post_at: 1_000_000 }],
  });
  live.ingest({ type: "session.execution.started", properties: { sessionID: "ses_1", task_id: "t-1" } });
  live.ingest({ type: "session.inbox.delivered", properties: { sessionID: "ses_1", type: "ASK" } });
  advance(1_000);
  await live.tick();
  const snap = live.snapshot("ses_1");
  assert.equal(snap.taskId, "t-1");
  assert.equal(snap.status, "running");
  assert.equal(snap.attached, false);
  assert.equal(snap.unread, 1);
  assert.equal(snap.asks, 1);
  assert.equal(live.snapshot("ses_missing"), null);
});

// ------------------------------------------------------------------ digest

test("renderBoardBlock is byte-capped, framed, and body-free", () => {
  const huge = "x".repeat(4000);
  const lanes = Array.from({ length: 40 }, (_, i) => ({ taskId: `t-${i}-${huge}`, status: huge }));
  const block = renderBoardBlock({
    taskId: huge,
    status: huge,
    worktreeId: huge,
    nextPost: huge,
    unread: 3,
    asks: 2,
    root: huge,
    attempts: 2,
    lanes,
    body: "SECRET_MESSAGE_BODY",
  });
  assert.ok(Buffer.byteLength(block, "utf8") <= 1024);
  assert.ok(block.startsWith("<board>"));
  assert.ok(block.endsWith("</board>"));
  assert.equal(block.includes("SECRET_MESSAGE_BODY"), false);
});

test("renderBoardBlock includes the core fields", () => {
  const block = renderBoardBlock({ taskId: "t-1", status: "running", unread: 2, asks: 1, nextPost: "STATUS" });
  assert.match(block, /task=t-1 status=running/);
  assert.match(block, /unread=2 asks=1/);
  assert.match(block, /next=STATUS/);
});

test("renderNudge is one bounded line for every kind", () => {
  const kinds = ["IDLE", "LOOP", "NO_PROGRESS", "UNREPORTED", "UNATTACHED", "ACK", "STATUS", "RESULT"];
  for (const kind of kinds) {
    const line = renderNudge(kind, { taskId: "t-1", worktreeId: "wt-t-1", header: "[t-1;wt-t-1]", tool: "bash", steps: 3, sinceSec: 400 });
    assert.equal(typeof line, "string");
    assert.equal(line.includes("\n"), false, `${kind} must be one line`);
    assert.ok(Buffer.byteLength(line, "utf8") <= 240);
    assert.ok(line.startsWith("[board] "));
  }
  assert.match(renderNudge("IDLE", { taskId: "t-1" }), /^\[board\] STALL:IDLE task=t-1\. Post STATUS now/);
});

test("renderConversationDigest is bounded, cursor-aware and body-clipped", () => {
  const messages = Array.from({ length: 30 }, (_, i) => ({
    id: `m-${i + 1}`,
    seq: i + 1,
    from: "ses_worker",
    to: "ALL",
    type: "INFO",
    body: `body ${i + 1} ` + "z".repeat(500),
  }));
  const digest = renderConversationDigest({ board: { messages }, cursorSeq: 10, who: "ses_worker", limit: 8 });
  assert.ok(Buffer.byteLength(digest, "utf8") <= 2048);
  assert.ok(digest.includes("#30"));
  assert.ok(digest.includes("#23"));
  assert.ok(!digest.includes("#9 "));
  assert.equal(digest.split("\n").length <= 11, true);
});

// ----------------------------------------------------------------- metrics

test("taskMetrics derives counters, elapsed and worktree state", () => {
  const task = {
    id: "t-1",
    title: "build",
    status: "running",
    agent: "worker",
    attempts: 1,
    started_at: 1_000,
    created_at: 500,
    last_post_at: 1_500,
    rounds: 2,
    metrics: {
      steps: 4,
      tool_calls: 7,
      stalls: 1,
      msgs: { INFO: 2, ASK: 1, RESULT: 0 },
      tokens: { input: 100, output: 20 },
      cost: 0.25,
      last_event_at: 1_800,
    },
    worktree: { id: "wt-t-1", path: "C:/wt", branch: "swarm/t-1", removed: false },
  };
  const metrics = taskMetrics(task, 2_000);
  assert.equal(metrics.id, "t-1");
  assert.equal(metrics.elapsed_ms, 1_000);
  assert.equal(metrics.steps, 4);
  assert.equal(metrics.tool_calls, 7);
  assert.equal(metrics.messages.ASK, 1);
  assert.equal(metrics.tokens.input, 100);
  assert.equal(metrics.cost, 0.25);
  assert.equal(metrics.last_event_age_ms, 200);
  assert.equal(metrics.worktree.branch, "swarm/t-1");
});

test("boardMetrics counts statuses, queue, running and stalled", () => {
  const list = [
    { id: "a", status: "ready", agent: "worker" },
    { id: "b", status: "running", agent: "worker", metrics: { msgs: { ASK: 1 } } },
    { id: "c", status: "stalled", agent: "worker" },
    { id: "d", status: "done", agent: "reviewer" },
    { id: "e", status: "queued", agent: "worker" },
  ];
  const metrics = boardMetrics(list, { max_workers: 3 });
  assert.equal(metrics.total, 5);
  assert.equal(metrics.running, 1);
  assert.equal(metrics.queue, 2);
  assert.equal(metrics.stalled, 1);
  assert.equal(metrics.free_slots, 2);
  assert.equal(metrics.by_status.done, 1);
  assert.equal(metrics.by_agent.reviewer, 1);

  const fromStateFile = boardMetrics({ root: "main", tasks: { a: list[0], b: list[1] }, order: ["a", "b"] });
  assert.equal(fromStateFile.total, 2);
});

test("formatTable renders aligned plain text", () => {
  const table = formatTable(
    [
      { id: "t-1", status: "running", msgs: 3 },
      { id: "t-2", status: "ready", msgs: 0 },
    ],
    ["id", "status", "msgs"],
  );
  const lines = table.split("\n");
  assert.equal(lines.length, 4);
  assert.match(lines[0], /^id\s+\|\s+status\s+\|\s+msgs$/);
  assert.match(lines[1], /^-+\+-+\+-+$/);
  assert.match(lines[2], /^t-1/);
  assert.equal(formatTable([], []), "");
  const objectCols = formatTable([{ a: 1 }], [{ key: "a", label: "A" }]);
  assert.match(objectCols, /^A$/m);
});
