// Tool surface tests. Pure helpers run unconditionally. Integration tests use
// the real BoardStore/TaskService when lane-store has landed; otherwise they
// skip with an explicit dependency message (CHARTER stop rule).

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  registerTools,
  parseHeader,
  headerFor,
  worktreeIdFor,
  worktreePermissions,
  resetRootCache,
  __toolsTest,
} from "../src/tools.js";
import { createWorktrees } from "../src/worktrees.js";

const hasRealStore = (() => {
  try {
    return fs.existsSync(new URL("../src/store.js", import.meta.url)) &&
      fs.existsSync(new URL("../src/tasks.js", import.meta.url));
  } catch {
    return false;
  }
})();

const SKIP = hasRealStore ? false : "lane-store not ready: src/store.js and/or src/tasks.js missing";

function fakeEditor() {
  const tools = new Map();
  return {
    tools,
    add(def) {
      if (!def || !def.name) throw new Error("tool without a name");
      if (tools.has(def.name)) throw new Error("duplicate tool " + def.name);
      tools.set(def.name, def);
    },
  };
}

const EXPECTED_TOOLS = [
  "board_attach",
  "board_post",
  "board_read",
  "board_reset",
  "board_task_create",
  "board_task_claim",
  "board_task_attach",
  "board_task_list",
  "board_task_metrics",
  "board_task_resume",
  "board_task_cancel",
  "board_worktree_remove",
  "board_verdict",
  "board_digest",
];

async function makeHarness() {
  resetRootCache();
  const { BoardStore } = await import("../src/store.js");
  const { TaskService } = await import("../src/tasks.js");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-tools-"));
  const wtRoot = path.join(dir, "wt");
  const store = new BoardStore({ dir });
  const moved = [];
  const updated = [];
  const interrupted = [];
  const removed = [];
  const worktrees = {
    async create(name) {
      const directory = path.join(wtRoot, String(name));
      fs.mkdirSync(directory, { recursive: true });
      return { directory, branch: "swarm/" + name, base: "HEAD" };
    },
    async remove(directory, force) {
      removed.push({ directory, force });
      fs.rmSync(directory, { recursive: true, force: true });
    },
    async list() {
      return [];
    },
  };
  const config = {
    max_workers: 3,
    max_attempts: 2,
    worktree_base: "HEAD",
    worker_agent: "worker",
  };
  const tasks = new TaskService({ store, config, worktrees });
  const ctx = {
    session: {
      async get({ sessionID }) {
        const parents = { ses_child: "ses_main", ses_child2: "ses_main" };
        return { sessionID, parentID: parents[sessionID] || null };
      },
      async move(input) {
        moved.push(input);
      },
      async update(input) {
        updated.push(input);
      },
      async interrupt(input) {
        interrupted.push(input);
      },
      async synthetic() {},
      async prompt() {},
    },
  };
  const editor = fakeEditor();
  const deps = {
    ctx,
    store,
    tasks,
    worktrees,
    config,
    admission: { beforeTool() {}, afterTool() {} },
    liveness: { snapshot() { return null; } },
    metrics: {
      taskMetrics(task) {
        return { id: task.id, status: task.status, msgs: task.metrics && task.metrics.msgs };
      },
      boardMetrics(list) {
        const counts = {};
        for (const t of list) counts[t.status] = (counts[t.status] || 0) + 1;
        return { counts, queue: counts.queued || 0, running: (counts.running || 0) + (counts.dispatching || 0) };
      },
      formatTable(rows, cols) {
        return [cols.join("\t"), ...rows.map((r) => cols.map((c) => r[c]).join("\t"))].join("\n");
      },
    },
    digest: { renderBoardBlock(s) { return "<board>" + (s && s.taskId) + "</board>"; } },
  };
  registerTools(editor, deps);
  const call = async (name, args, context = { sessionID: "ses_main", messageID: "m1" }) => {
    const tool = editor.tools.get(name);
    assert.ok(tool, "missing tool " + name);
    const out = await tool.execute(args || {}, context);
    assert.equal(typeof out.content, "string");
    return out.content;
  };
  return { dir, store, tasks, editor, deps, call, moved, updated, interrupted, removed };
}

test("pure: header parse/format round-trip", () => {
  const h = headerFor("t-abc", "wt-t-abc");
  assert.equal(h, "[t-abc;wt-t-abc]");
  assert.equal(worktreeIdFor("t-abc"), "wt-t-abc");
  const p = parseHeader(h + "\nbody line");
  assert.deepEqual([p.ok, p.taskId, p.worktreeId, p.rest], [true, "t-abc", "wt-t-abc", "body line"]);
  assert.equal(parseHeader("").ok, false);
  assert.equal(parseHeader("no header").ok, false);
  assert.equal(parseHeader("[bad id;wt-x]").ok, false);
  assert.equal(parseHeader("  [t-1;wt-t-1]  ").ok, true);
});

test("pure: worktree permissions deny writes outside, allow inside", () => {
  const rules = worktreePermissions("C:\\work\\trees\\wt-t-1");
  const editDeny = rules.find((r) => r.action === "edit" && r.resource === "*");
  const editAllow = rules.find((r) => r.action === "edit" && r.resource === "C:/work/trees/wt-t-1/**");
  assert.equal(editDeny && editDeny.effect, "deny");
  assert.equal(editAllow && editAllow.effect, "allow");
  assert.ok(rules.some((r) => r.action === "read" && r.effect === "allow"));
  assert.equal(rules.some((r) => r.action === "shell" && r.effect === "allow"), false);
});

test("pure: worktree adapter speaks the V2 input shapes", async () => {
  const calls = [];
  const ctx = {
    location: { project: { id: "prj-1" } },
    worktree: {
      async create(input) {
        calls.push(["create", input]);
        return { directory: "/host-made/wt-t-1", type: "worktree" };
      },
      async remove(input) {
        calls.push(["remove", input]);
      },
      async list(input) {
        calls.push(["list", input]);
        return [];
      },
    },
  };
  const worktrees = createWorktrees(ctx, { worktree_base: "main" });
  const made = await worktrees.create("wt-t-1", "HEAD");
  assert.deepEqual(calls[0][1], {
    projectID: "prj-1",
    name: "wt-t-1",
    from: "HEAD",
  });
  assert.equal(calls[0][1].directory, undefined);
  assert.equal(calls[0][1].sourceDirectory, undefined);
  assert.equal(calls[0][1].branch, undefined);
  assert.equal(made.directory, "/host-made/wt-t-1");
  await worktrees.remove("/repo-wt/wt-t-1", true);
  assert.deepEqual(calls[1][1], { projectID: "prj-1", directory: "/repo-wt/wt-t-1", force: true });
  await worktrees.list();
  assert.deepEqual(calls[2][1], { projectID: "prj-1" });
});

test("pure: worktree adapter throws without projectID", () => {
  assert.throws(() => createWorktrees({ worktree: {} }, {}), /worktree: projectID unavailable/);
  const fromConfig = createWorktrees({ worktree: {} }, { project_id: "prj-2" });
  assert.ok(fromConfig);
});

test("pure: message caps and defaults", () => {
  assert.equal(__toolsTest.MAX_BODY, 4096);
  assert.equal(__toolsTest.MAX_MSGS, 1000);
  assert.equal(__toolsTest.DEFAULT_CONFIG.max_workers, 3);
  assert.deepEqual(__toolsTest.normalizeList("a, b ,c"), ["a", "b", "c"]);
});

test("legacy post/read/attach/reset contract", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    const attached = await h.call("board_attach", { root: "ses_main" }, { sessionID: "ses_main" });
    assert.equal(JSON.parse(attached).ok, true);

    const posted = JSON.parse(
      await h.call("board_post", { to: "ALL", type: "INFO", body: "hello board" }, { sessionID: "ses_main", messageID: "p1" }),
    );
    assert.equal(posted.from, "main");
    assert.equal(posted.to, "ALL");
    assert.equal(posted.type, "INFO");
    assert.match(posted.receipt, /does not wake/i);

    const read = JSON.parse(await h.call("board_read", { limit: 10 }, { sessionID: "ses_main" }));
    assert.equal(read.messages.length, 1);
    assert.equal(read.messages[0].body, "hello board");
    assert.deepEqual(
      Object.keys(read.messages[0]).filter((k) => k !== "task_id").sort(),
      ["body", "from", "id", "reply_to", "seq", "to", "ts", "type"],
    );
    assert.equal(read.cursor, read.messages[0].id);
    assert.equal(read.hasMore, false);
    assert.ok(read.participants.includes("main"));
    assert.ok(Array.isArray(read.tasks));

    const reset = JSON.parse(await h.call("board_reset", { revision: 1 }, { sessionID: "ses_main" }));
    assert.equal(reset.ok, true);
    const stale = JSON.parse(await h.call("board_reset", { revision: 99 }, { sessionID: "ses_main" }));
    assert.equal(stale.error, "Conflict");
    const nonRoot = JSON.parse(await h.call("board_reset", { revision: 0 }, { sessionID: "ses_child" }));
    assert.equal(nonRoot.error, "Conflict");
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("task create/claim/attach moves session and scopes permissions", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "ses_main" }, { sessionID: "ses_main" });
    const created = JSON.parse(
      await h.call(
        "board_task_create",
        { title: "build auth", deps: [], brief: ".opencode/swarm/briefs/s/t-1.md" },
        { sessionID: "ses_main" },
      ),
    );
    assert.match(created.task_id, /^t-/);
    assert.equal(created.worktree_id, "wt-" + created.task_id);
    assert.equal(created.header, `[${created.task_id};${created.worktree_id}]`);

    const claimed = JSON.parse(await h.call("board_task_claim", { task_id: created.task_id }, { sessionID: "ses_main" }));
    assert.equal(claimed.task_id, created.task_id);
    assert.ok(claimed.worktree);

    const attached = JSON.parse(
      await h.call("board_task_attach", { header: created.header }, { sessionID: "ses_child" }),
    );
    assert.equal(attached.ok, true);
    assert.equal(attached.task_id, created.task_id);
    assert.equal(attached.worktree, claimed.worktree);

    assert.equal(h.moved.length, 1);
    assert.deepEqual(h.moved[0], { sessionID: "ses_child", directory: claimed.worktree });
    assert.equal(h.updated.length, 1);
    assert.equal(h.updated[0].sessionID, "ses_child");
    assert.ok(Array.isArray(h.updated[0].permissions));
    assert.ok(
      h.updated[0].permissions.some((r) => r.action === "write" && r.effect === "deny" && r.resource === "*"),
    );

    const task = h.tasks.get("ses_main", created.task_id);
    assert.equal(task.session_id, "ses_child");
    assert.equal(task.status, "running");
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("post to task id resolves its bound session; worker header enforced", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "ses_main" }, { sessionID: "ses_main" });
    const created = JSON.parse(
      await h.call("board_task_create", { title: "lane" }, { sessionID: "ses_main" }),
    );
    const header = created.header;
    await h.call("board_task_claim", { task_id: created.task_id }, { sessionID: "ses_main" });
    await h.call("board_task_attach", { header }, { sessionID: "ses_child" });

    const ack = JSON.parse(
      await h.call(
        "board_post",
        { to: "main", type: "INFO", body: header + " ACK: brief received" },
        { sessionID: "ses_child", messageID: "c1" },
      ),
    );
    assert.equal(ack.to, "main");

    const noHeader = JSON.parse(
      await h.call(
        "board_post",
        { to: "main", type: "INFO", body: "forgot the header" },
        { sessionID: "ses_child", messageID: "c2" },
      ),
    );
    assert.equal(noHeader.error, "Conflict");

    const direct = JSON.parse(
      await h.call(
        "board_post",
        { to: created.task_id, type: "ASK", body: "need decision" },
        { sessionID: "ses_main", messageID: "m2" },
      ),
    );
    assert.equal(direct.to, "ses_child");
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("named board root resolves through the parent's bind for workers", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "swarm-x" }, { sessionID: "ses_main" });
    const created = JSON.parse(
      await h.call("board_task_create", { title: "named root" }, { sessionID: "ses_main" }),
    );
    await h.call("board_task_claim", { task_id: created.task_id }, { sessionID: "ses_main" });
    const attached = JSON.parse(
      await h.call("board_task_attach", { header: created.header }, { sessionID: "ses_child" }),
    );
    assert.equal(attached.ok, true);
    assert.equal(h.tasks.get("swarm-x", created.task_id).session_id, "ses_child");
    const read = JSON.parse(await h.call("board_read", {}, { sessionID: "ses_main" }));
    assert.ok(read.tasks.some((t) => t.id === created.task_id));
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("task list/metrics/verdict/resume/cancel/remove/digest", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "ses_main" }, { sessionID: "ses_main" });
    const t1 = JSON.parse(await h.call("board_task_create", { title: "one" }, { sessionID: "ses_main" }));
    const t2 = JSON.parse(await h.call("board_task_create", { title: "two" }, { sessionID: "ses_main" }));

    const list = await h.call("board_task_list", {}, { sessionID: "ses_main" });
    assert.ok(list.includes(t1.task_id));
    assert.ok(list.includes(t2.task_id));

    const one = JSON.parse(await h.call("board_task_metrics", { task_id: t1.task_id }, { sessionID: "ses_main" }));
    assert.equal(one.task_id, t1.task_id);
    const board = JSON.parse(await h.call("board_task_metrics", {}, { sessionID: "ses_main" }));
    assert.ok(board.board.counts);

    const done = JSON.parse(
      await h.call(
        "board_verdict",
        { task_id: t1.task_id, verdict: "done", evidence: "tests pass" },
        { sessionID: "ses_main" },
      ),
    );
    assert.equal(done.status, "done");

    await h.call("board_task_claim", { task_id: t2.task_id }, { sessionID: "ses_main" });
    await h.call("board_task_attach", { header: t2.header }, { sessionID: "ses_child2" });
    const cancelled = JSON.parse(
      await h.call("board_task_cancel", { task_id: t2.task_id, reason: "scope cut" }, { sessionID: "ses_main" }),
    );
    assert.equal(cancelled.status, "cancelled");
    assert.equal(h.interrupted[0].sessionID, "ses_child2");

    const resumedTask = await h.tasks.transition("ses_main", t2.task_id, "failed", {});
    assert.equal(resumedTask.status, "failed");
    const resumed = JSON.parse(
      await h.call("board_task_resume", { task_id: t2.task_id, note: "retry" }, { sessionID: "ses_main" }),
    );
    assert.equal(resumed.status, "ready");

    const removedOut = JSON.parse(
      await h.call("board_worktree_remove", { task_id: t2.task_id, force: true }, { sessionID: "ses_main" }),
    );
    assert.equal(removedOut.ok, true);
    assert.equal(h.removed.length, 1);
    assert.equal(h.tasks.get("ses_main", t2.task_id).worktree.removed, true);

    const digest = await h.call("board_digest", {}, { sessionID: "ses_main" });
    assert.match(digest, /BOARD ROOT: ses_main/);
    assert.match(digest, /free slots:/);
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("named root: a bound session is an authorized caller", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "swarm-x" }, { sessionID: "ses_main" });
    assert.equal(h.store.isCallerAuthorized("swarm-x", "ses_main"), true);

    const t1 = JSON.parse(await h.call("board_task_create", { title: "one" }, { sessionID: "ses_main" }));
    await h.call("board_task_claim", { task_id: t1.task_id }, { sessionID: "ses_main" });
    await h.call("board_task_attach", { header: t1.header }, { sessionID: "ses_child" });
    assert.equal(h.store.isCallerAuthorized("swarm-x", "ses_child"), true);

    const t2 = JSON.parse(await h.call("board_task_create", { title: "two" }, { sessionID: "ses_main" }));
    const admitted = await h.tasks.admit("swarm-x", t2.header, "ses_child");
    assert.equal(admitted.ok, true);
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("named root: an unbound caller is refused", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "swarm-x" }, { sessionID: "ses_main" });
    const t1 = JSON.parse(await h.call("board_task_create", { title: "one" }, { sessionID: "ses_main" }));
    assert.equal(h.store.isCallerAuthorized("swarm-x", "ses_stranger"), false);
    const refused = await h.tasks.admit("swarm-x", t1.header, "ses_stranger");
    assert.equal(refused.ok, false);
    assert.equal(refused.reason, "caller not allowed");
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});

test("main-only tools accept a bound caller and refuse an unbound one", { skip: SKIP }, async () => {
  const h = await makeHarness();
  try {
    await h.call("board_attach", { root: "swarm-x" }, { sessionID: "ses_main" });
    const t1 = JSON.parse(await h.call("board_task_create", { title: "one" }, { sessionID: "ses_main" }));
    await h.call("board_task_claim", { task_id: t1.task_id }, { sessionID: "ses_main" });
    await h.call("board_task_attach", { header: t1.header }, { sessionID: "ses_child" });

    const calls = [
      ["board_reset", { revision: 0 }],
      ["board_task_resume", { task_id: t1.task_id }],
      ["board_task_cancel", { task_id: t1.task_id }],
      ["board_verdict", { task_id: t1.task_id, verdict: "done", evidence: "ok" }],
    ];
    for (const [name, args] of calls) {
      const bound = await h.call(name, args, { sessionID: "ses_child" });
      assert.doesNotMatch(bound, /Only the root/, name + " should accept a bound caller");
    }
    // An unbound session pointed at the named root by the environment.
    const previous = process.env.OPENCODE_BOARD_ROOT;
    process.env.OPENCODE_BOARD_ROOT = "swarm-x";
    resetRootCache();
    try {
      assert.equal(h.store.isCallerAuthorized("swarm-x", "ses_stranger"), false);
      for (const [name, args] of calls) {
        const unbound = await h.call(name, args, { sessionID: "ses_stranger" });
        assert.match(unbound, /Only the root/, name + " should refuse an unbound caller");
      }
    } finally {
      if (previous === undefined) delete process.env.OPENCODE_BOARD_ROOT;
      else process.env.OPENCODE_BOARD_ROOT = previous;
      resetRootCache();
    }
  } finally {
    fs.rmSync(h.dir, { recursive: true, force: true });
  }
});
