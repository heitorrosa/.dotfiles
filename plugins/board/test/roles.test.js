// Bound-role permission matrix: the table is the source of truth and the
// default is deny. Pure unit tests; the hook wiring is covered in hooks.test.js.
import { test } from "node:test";
import assert from "node:assert/strict";

import {
  BOARD_TOOLS,
  ROLES,
  ROLE_TOOLS,
  allowedTools,
  can,
  check,
  createRoleGate,
  identityRole,
  normalizeRoleName,
  resolveRole,
  toolName,
} from "../src/roles.js";
import { registerTools } from "../src/tools/index.js";

test("the matrix covers exactly the board tools registerTools registers", () => {
  const names = [];
  registerTools(
    { add: (tool) => names.push(tool.name) },
    { store: {}, tasks: {}, config: {}, ctx: {}, worktrees: {} },
  );
  assert.deepEqual([...names].sort(), [...BOARD_TOOLS].sort());
  for (const role of ROLES) assert.ok(Array.isArray(ROLE_TOOLS[role]), role);
});

test("each role gets exactly its allowlist and nothing else", () => {
  const expected = {
    conductor: BOARD_TOOLS,
    reviewer: [
      "board_read",
      "board_digest",
      "board_task_list",
      "board_task_metrics",
      "board_verdict",
    ],
    worker: [
      "board_read",
      "board_digest",
      "board_task_list",
      "board_task_metrics",
      "board_post",
      "board_task_attach",
    ],
    unbound: [
      "board_read",
      "board_digest",
      "board_task_list",
      "board_task_metrics",
      "board_attach",
      "board_task_attach",
    ],
  };
  for (const role of ROLES) {
    for (const tool of BOARD_TOOLS) {
      assert.equal(can(role, tool), expected[role].includes(tool), `${role} ${tool}`);
    }
  }
});

test("worker: may post/read/digest/attach, never verdict or task lifecycle", () => {
  for (const tool of ["board_post", "board_read", "board_digest", "board_task_attach"]) {
    assert.equal(can("worker", tool), true, tool);
  }
  for (const tool of [
    "board_verdict",
    "board_task_create",
    "board_task_cancel",
    "board_task_claim",
    "board_task_resume",
    "board_worktree_remove",
    "board_merge",
    "board_reset",
    "board_attach",
  ]) {
    assert.equal(can("worker", tool), false, tool);
  }
});

test("reviewer: may verdict and read, no posts, lifecycle, role switch, or merge", () => {
  for (const tool of ["board_verdict", "board_read", "board_digest", "board_task_list"]) {
    assert.equal(can("reviewer", tool), true, tool);
  }
  for (const tool of [
    "board_post",
    "board_task_create",
    "board_task_cancel",
    "board_task_claim",
    "board_task_resume",
    "board_worktree_remove",
    "board_merge",
    "board_reset",
    "board_attach",
    "board_task_attach",
  ]) {
    assert.equal(can("reviewer", tool), false, tool);
  }
});

test("conductor: every board tool", () => {
  for (const tool of BOARD_TOOLS) assert.equal(can("conductor", tool), true, tool);
});

test("unbound and unknown roles: reads yes, mutations no", () => {
  for (const role of ["unbound", "auditor", null, ""]) {
    for (const tool of ["board_read", "board_digest", "board_task_list", "board_task_metrics"]) {
      assert.equal(can(role, tool), true, `${role} ${tool}`);
    }
    for (const tool of [
      "board_post",
      "board_task_create",
      "board_task_claim",
      "board_task_cancel",
      "board_verdict",
      "board_worktree_remove",
      "board_merge",
      "board_reset",
    ]) {
      assert.equal(can(role, tool), false, `${role} ${tool}`);
    }
  }
});

test("default deny: an unlisted board tool is refused with a clear error", () => {
  for (const role of ["worker", "reviewer", "unbound"]) {
    assert.equal(can(role, "board_future_tool"), false, role);
  }
  const denied = check("worker", "board_verdict");
  assert.equal(denied.ok, false);
  assert.match(denied.error, /ROLE DENIED/);
  assert.match(denied.error, /worker/);
  assert.match(denied.error, /board_verdict/);
  assert.equal(check("worker", "board_post").ok, true);
});

test("non-board tools are not governed; namespaced names resolve to the last segment", () => {
  assert.equal(can("unbound", "edit"), true);
  assert.equal(can("unbound", "subagent"), true);
  assert.equal(can("worker", "mcp__board__board_verdict"), false);
  assert.equal(can("worker", "board.board_post"), true);
  assert.equal(toolName("mcp__board__board_post"), "board_post");
});

test("role aliases normalize; unknown values stay null", () => {
  assert.equal(normalizeRoleName("prime"), "conductor");
  assert.equal(normalizeRoleName("Main"), "conductor");
  assert.equal(normalizeRoleName("reviewer"), "reviewer");
  assert.equal(normalizeRoleName("auditor"), null);
  assert.equal(normalizeRoleName(null), null);
});

test("identityRole: a task-bound session is worker or reviewer, never conductor", () => {
  assert.equal(identityRole(null), null);
  assert.equal(identityRole({ task: { id: "t1" }, role: "worker" }), "worker");
  assert.equal(identityRole({ task: { id: "t1" }, role: "reviewer" }), "reviewer");
  assert.equal(identityRole({ task: { id: "t1" } }), "worker");
});

test("resolveRole: root and main are conductor; task identities win first", async () => {
  assert.equal(await resolveRole({ sessionID: "root", root: "root" }), "conductor");
  const store = { isCallerMain: async (_root, sid) => sid === "main" };
  assert.equal(await resolveRole({ sessionID: "main", root: "root", store }), "conductor");
  assert.equal(await resolveRole({ sessionID: "child", root: "root", store }), "unbound");
  assert.equal(
    await resolveRole({ sessionID: "main", root: "root", store, identity: { task: { id: "t" }, role: "worker" } }),
    "worker",
  );
  assert.equal(
    await resolveRole({ sessionID: "seat", root: "root", store, identity: { task: { id: "t" }, role: "reviewer" } }),
    "reviewer",
  );
});

test("role gate: worker verdict is blocked, worker post and reviewer verdict pass", async () => {
  const gate = createRoleGate();
  const worker = { task: { id: "t1" }, role: "worker" };
  const blocked = await gate.beforeTool({ tool: "board_verdict", sessionID: "ses_w" }, { root: "root", identity: worker });
  assert.equal(blocked.block, true);
  assert.match(blocked.content, /ROLE DENIED/);

  assert.equal(
    await gate.beforeTool({ tool: "board_post", sessionID: "ses_w" }, { root: "root", identity: worker }),
    undefined,
  );
  assert.equal(
    await gate.beforeTool(
      { tool: "board_verdict", sessionID: "ses_r" },
      { root: "root", identity: { task: { id: "t1" }, role: "reviewer" } },
    ),
    undefined,
  );
  const reviewerPost = await gate.beforeTool(
    { tool: "board_post", sessionID: "ses_r" },
    { root: "root", identity: { task: { id: "t1" }, role: "reviewer" } },
  );
  assert.equal(reviewerPost.block, true);
  assert.match(reviewerPost.content, /ROLE DENIED/);
  const reviewerMerge = await gate.beforeTool(
    { tool: "board_merge", sessionID: "ses_r" },
    { root: "root", identity: { task: { id: "t1" }, role: "reviewer" } },
  );
  assert.equal(reviewerMerge.block, true);
});

test("role gate: unbound mutation is denied, read passes, conductor creates", async () => {
  const gate = createRoleGate();
  const denied = await gate.beforeTool({ tool: "board_task_create", sessionID: "ses_x" }, { root: "root" });
  assert.equal(denied.block, true);
  assert.equal(await gate.beforeTool({ tool: "board_read", sessionID: "ses_x" }, { root: "root" }), undefined);
  assert.equal(await gate.beforeTool({ tool: "board_task_create", sessionID: "root" }, { root: "root" }), undefined);
});

test("role gate: non-board tools are passed through untouched", async () => {
  const gate = createRoleGate();
  assert.equal(await gate.beforeTool({ tool: "edit", sessionID: "ses_x" }, { root: "root" }), undefined);
});
