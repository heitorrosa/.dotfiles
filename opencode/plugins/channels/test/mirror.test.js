// Harness mirror: configured channel receives one compact line per board
// mutation, posted lazily as member "harness". Fake store, no host package.
import { test } from "node:test";
import assert from "node:assert/strict";
import { registerChannelsHooks } from "../src/hooks.js";

function setup({ config = {}, postThrows = false } = {}) {
  const hookFns = {};
  const ctx = { tool: { hook: async (name, fn) => { hookFns[name] = fn; return { dispose: async () => {} }; } } };
  const posted = [];
  const joins = [];
  const store = {
    list: async () => [],
    read: async () => ({ messages: [], hasMore: false }),
    join: async (id, member) => { joins.push({ id, member }); },
    post: async (id, msg) => {
      if (postThrows) throw new Error("boom");
      posted.push({ id, msg });
      return { seq: posted.length };
    },
  };
  return { hookFns, ctx, store, posted, joins, config };
}

const ev = (tool, input = {}, result = {}, overrides = {}) => ({
  tool,
  sessionID: "ses_abc1234",
  input,
  result: { content: JSON.stringify(result) },
  ...overrides,
});

async function run(s, event) {
  await registerChannelsHooks(s.ctx, { store: s.store, config: s.config });
  await s.hookFns["execute.after"](event);
}

test("each mapped tool posts one line with the session prefix", async () => {
  const cases = [
    [
      "board_task_create",
      { title: "Fix widget" },
      { task_id: "t-1", title: "Fix widget" },
      "ses_abc1: [task] created t-1 Fix widget",
    ],
    ["board_verdict", { task_id: "t-1", verdict: "done" }, {}, "ses_abc1: [task] t-1 done"],
    ["board_task_resume", { task_id: "t-1" }, {}, "ses_abc1: [task] resumed t-1"],
    ["board_task_cancel", { task_id: "t-1", reason: "x" }, {}, "ses_abc1: [task] cancelled t-1"],
    [
      "board_post",
      { type: "ASK", task_id: "t-1", body: "need the interface fact" },
      {},
      "ses_abc1: [board] ASK t-1: need the interface fact",
    ],
    ["board_post", { type: "ASK", body: "no task id" }, {}, "ses_abc1: [board] ASK -: no task id"],
  ];
  for (const [tool, input, result, expected] of cases) {
    const s = setup({ config: { mirror_channel: "c1" } });
    await run(s, ev(tool, input, result));
    assert.equal(s.posted.length, 1, `${tool} posts once`);
    assert.equal(s.posted[0].id, "c1");
    assert.equal(s.posted[0].msg.text, expected, `${tool} line`);
    assert.equal(s.posted[0].msg.from, "harness");
    assert.equal(s.posted[0].msg.member_id, "harness");
  }
});

test("INFO/RESULT/VETO/HOLD board posts mirror nothing", async () => {
  for (const type of ["INFO", "RESULT", "VETO", "HOLD"]) {
    const s = setup({ config: { mirror_channel: "c1" } });
    await run(s, ev("board_post", { type, body: "status" }, {}));
    assert.equal(s.posted.length, 0, `${type} silent`);
  }
});

test("join happens once, lazily, as member harness", async () => {
  const s = setup({ config: { mirror_channel: "c1" } });
  await registerChannelsHooks(s.ctx, { store: s.store, config: s.config });
  await s.hookFns["execute.after"](ev("board_task_resume", { task_id: "t-1" }));
  await s.hookFns["execute.after"](ev("board_task_resume", { task_id: "t-2" }));
  assert.equal(s.joins.length, 1);
  assert.deepEqual(s.joins[0], { id: "c1", member: { member_id: "harness", label: "harness" } });
  assert.equal(s.posted.length, 2);
});

test("a store throw is swallowed and the tool result is untouched", async () => {
  const s = setup({ config: { mirror_channel: "c1" }, postThrows: true });
  const event = ev("board_task_create", { title: "x" }, { task_id: "t-9" });
  const before = event.result.content;
  await run(s, event);
  assert.equal(event.result.content, before);
});

test("no mirror when mirror_channel is null", async () => {
  const s = setup({ config: {} });
  await run(s, ev("board_task_create", { title: "x" }, { task_id: "t-1" }));
  assert.equal(s.posted.length, 0);
  assert.equal(s.joins.length, 0);
});

test("long ASK stays one line, at most 200 chars", async () => {
  const s = setup({ config: { mirror_channel: "c1" } });
  await run(s, ev("board_post", { type: "ASK", body: "word ".repeat(200) }, {}));
  const line = s.posted[0].msg.text;
  assert.ok(line.length <= 200, `length ${line.length}`);
  assert.ok(!line.includes("\n"));
});
