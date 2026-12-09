// 1:1 proof against the pre-split board tree: the split modules must expose the
// same public surface and produce the same scripted behaviour as the monoliths.
// Skips only when the fallback tree is absent; in this worktree it runs.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const OLD_ROOT = "C:/Users/Administrator/.local/share/opencode/swarm-refactor/board/src";
const HAVE_OLD = fs.existsSync(path.join(OLD_ROOT, "liveness.js"));
const loadFile = (file) => import(pathToFileURL(file).href);
const oldModule = (rel) => loadFile(path.join(OLD_ROOT, rel));
const newModule = (rel) => import(new URL(`../src/${rel}`, import.meta.url));

// strict=true asserts the exact export-key set; split modules (admission,
// tasks) assert every old public name survives somewhere in the folder and
// that the folder index adds no name the old module did not export.
const EXPORT_MODULES = [
  { name: "liveness", oldFile: "liveness.js", newFiles: ["liveness/index.js"], strict: true },
  {
    name: "admission",
    oldFile: "admission.js",
    newFiles: ["admission/index.js", "admission/brief.js", "admission/result.js", "ids.js"],
    strict: false,
    indexFile: "admission/index.js",
    // parseHeaderLine was a rename of ids.parseHeader in the old barrel.
    aliases: { parseHeaderLine: "parseHeader" },
    // Deterministic attach adds a module-level dispatch registry.
    extraExports: ["setPending", "getPending", "takePendingForParent", "prunePending", "hasPending",
      "ADMISSION_UNAVAILABLE", "AdmissionUnavailableError", "ADMISSION_TTL_MS", "loadAdmission"],
  },
  {
    name: "tasks",
    oldFile: "tasks.js",
    newFiles: ["tasks/index.js", "tasks/rules.js"],
    strict: false,
    indexFile: "tasks/index.js",
  },
  { name: "gates/review-gate", oldFile: "review-gate.js", newFiles: ["gates/review-gate.js"], strict: true },
  // The review-policy surface was regenerated with the state-derived model:
  // REVIEW_NOTE_RE is gone and pendingReviewsFor is public.
  { name: "gates/review-policy", oldFile: "review-policy.js", newFiles: ["gates/review-policy.js"], strict: true,
    expected: ["REVIEW_NOTE_RE", "normalizeReview", "pendingReviewsFor", "reviewWakeText"] },
  { name: "gates/status-gate", oldFile: "status-gate.js", newFiles: ["gates/status-gate.js"], strict: true },
  { name: "host/binding", oldFile: "binding.js", newFiles: ["host/binding.js"], strict: true,
    extraExports: ["attachReviewerSession"] },
  { name: "tools barrel", oldFile: "tools.js", newFiles: ["tools.js"], strict: true },
];

let cases = 0;

// Fixed clock shared by the lifecycle run and its expected snapshot.
const CLOCK = 9000000;

function tmpDir(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "board-equivalence-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test("equivalence: export surfaces", { skip: !HAVE_OLD && "pre-split tree not found" }, async () => {
  for (const mod of EXPORT_MODULES) {
    const before = await oldModule(mod.oldFile);
    const olds = Object.keys(before).sort();
    if (mod.strict) {
      const after = await newModule(mod.newFiles[0]);
      const extra = new Set(mod.extraExports || []);
      const afterKeys = new Set(Object.keys(after));
      for (const key of extra) afterKeys.delete(key);
      const expectedKeys = mod.expected ? [...mod.expected].sort() : olds;
      assert.deepEqual([...afterKeys].sort(), expectedKeys, `${mod.name}: export keys`);
      for (const key of extra) assert.equal(key in after, true, `${mod.name}: extra export ${key} present`);
      for (const key of olds) {
        if (key in after) assert.equal(typeof after[key], typeof before[key], `${mod.name}.${key} type`);
      }
    } else {
      const merged = {};
      for (const rel of mod.newFiles) Object.assign(merged, await newModule(rel));
      for (const key of olds) {
        const mapped = (mod.aliases && mod.aliases[key]) || key;
        assert.equal(mapped in merged, true, `${mod.name}: ${key} survives as ${mapped}`);
        assert.equal(typeof merged[mapped], typeof before[key], `${mod.name}.${key} type`);
      }
      const index = await newModule(mod.indexFile);
      const extra = new Set(mod.extraExports || []);
      for (const key of Object.keys(index)) {
        if (extra.has(key)) continue;
        assert.equal(olds.includes(key), true, `${mod.name} index adds export ${key} absent from the old module`);
      }
      for (const key of extra) assert.equal(key in index, true, `${mod.name}: extra export ${key} present`);
    }
    cases += 1;
  }
  assert.ok(EXPORT_MODULES.length >= 8);
});

async function runLiveness(createLiveness) {
  let clock = 5000;
  const liveness = createLiveness({ now: () => clock, config: { root: "eqroot" } });
  const events = [
    { type: "session.execution.started", data: { sessionID: "ses_a", taskID: "t-eq" } },
    { type: "session.step.started", data: { sessionID: "ses_a" } },
    { type: "session.tool.called", data: { sessionID: "ses_a", tool: "bash" } },
    { type: "session.tool.called", data: { sessionID: "ses_a", tool: "bash" } },
    { type: "session.step.ended", data: { sessionID: "ses_a" } },
    { type: "session.status", data: { sessionID: "ses_a", status: { type: "idle" } } },
    { type: "session.inbox.delivered", data: { sessionID: "ses_a", messageType: "ASK" } },
    { type: "board.task.attached", properties: { sessionID: "ses_b", taskID: "t-b" } },
    { type: "session.usage.updated", data: { sessionID: "ses_a", tokens: { input: 10 }, cost: 0.5 } },
  ];
  for (const event of events) {
    clock += 1000;
    liveness.ingest(event);
  }
  const out = {
    a: liveness.snapshot("ses_a"),
    b: liveness.snapshot("ses_b"),
    missing: liveness.snapshot("ses_missing"),
    live: liveness.isLive("eqroot"),
    dead: liveness.isLive("other"),
  };
  liveness.stop();
  return out;
}

test("equivalence: liveness scripted events", { skip: !HAVE_OLD && "pre-split tree not found" }, async () => {
  const before = await oldModule("liveness.js");
  const after = await newModule("liveness/index.js");
  assert.deepEqual(await runLiveness(after.createLiveness), await runLiveness(before.createLiveness));
  cases += 1;
});

async function runAdmission(createAdmission, dir) {
  const brief = path.join(dir, "brief.md");
  fs.writeFileSync(brief, "# equivalence brief\n");
  const out = {};
  const mk = (tasks) =>
    createAdmission({ config: { admission_mode: "manual", canonical_dir: dir, root: "eqroot" }, tasks });

  const invalidInput = { prompt: "no header here" };
  out.invalid = await mk({}).beforeTool({
    tool: "subagent",
    sessionID: "ses_p",
    root: "eqroot",
    input: invalidInput,
  });

  out.refused = await mk({
    async admit() {
      return { ok: false, reason: "caller not allowed" };
    },
  }).beforeTool({ tool: "subagent", sessionID: "ses_p", root: "eqroot", input: { prompt: "[t-x;wt-t-x]\nhi" } });

  const task = {
    id: "t-eq",
    workspace: "read",
    brief,
    worktree: { id: "wt-t-eq", path: dir, mode: "read" },
  };
  const allowedInput = { prompt: "[t-eq;wt-t-eq]\ndo the work" };
  out.allowed = await mk({
    async admit() {
      return { ok: true, task };
    },
    async release() {},
  }).beforeTool({ tool: "subagent", sessionID: "ses_p", root: "eqroot", input: allowedInput });
  out.prompt = allowedInput.prompt;
  return out;
}

test("equivalence: admission decisions", { skip: !HAVE_OLD && "pre-split tree not found" }, async (t) => {
  const dir = tmpDir(t);
  const before = await oldModule("admission.js");
  const after = await newModule("admission/index.js");
  const oldOut = await runAdmission(before.createAdmission, dir);
  const newOut = await runAdmission(after.createAdmission, dir);
  assert.deepEqual(newOut, oldOut);
  // Three crafted events: invalid header, refused admission, admitted rewrite.
  assert.equal(oldOut.invalid.block, true);
  assert.equal(oldOut.refused.block, true);
  assert.equal(oldOut.allowed, undefined);
  cases += 3;
});

async function runTasks(TaskService, BoardStore, storeDir, baseDir) {
  const clock = CLOCK;
  const store = new BoardStore({ dir: storeDir });
  // read workspaces borrow the canonical dir; the stub only satisfies the
  // claim() guard that a worktree surface was injected.
  const tasks = new TaskService({
    store,
    worktrees: {},
    config: { max_workers: 3, canonical_dir: baseDir },
    now: () => clock,
  });
  const root = "eqroot";
  const created = await tasks.create(root, { title: "equiv", workspace: "read" });
  const afterCreate = await tasks.get(root, created.id);
  await tasks.admit(root, created.header, root);
  const claimed = await tasks.claim(root, created.id, { workspace: "read", baseDir });
  const bound = await tasks.bindSession(root, created.id, "ses-eq");
  const transitioned = await tasks.transition(root, created.id, "review", { last_post_at: clock });
  const released = await tasks.release(root, created.id);
  const final = await tasks.get(root, created.id);
  const raw = JSON.stringify({ afterCreate, claimed, bound, transitioned, released, final });
  return JSON.parse(raw.split(created.id).join("<task>"));
}

// The pre-split tree still has kind/review_of and defaults review_mode to
// subagent. The state-derived model drops kind/review_of and starts a plain
// create at review_mode none; rewrite the old snapshot to that exact shape so
// every other field is still compared strictly.
function toReviewModel(run) {
  const out = {};
  for (const [step, task] of Object.entries(run)) {
    const next = { ...task };
    delete next.kind;
    delete next.review_of;
    Object.assign(next, {
      review_mode: "none",
      review_state: "none",
      reviewer_session_id: null,
      reviewer_session_ids: [],
      review_requested_at: null,
      review_started_at: null,
      review_round: 0,
      review_deadline_at: null,
    });
    // attempt_log is an intentional persisted field the pre-split tree lacks:
    // admission opens one entry, bindSession fills its session, and review
    // neither closes nor reopens it.
    next.attempt_log =
      step === "afterCreate"
        ? []
        : [{ attempt: 1, at: CLOCK, session_id: step === "claimed" ? null : "ses-eq", outcome: null }];
    out[step] = next;
  }
  return out;
}

test("equivalence: TaskService lifecycle", { skip: !HAVE_OLD && "pre-split tree not found" }, async (t) => {
  const base = tmpDir(t);
  const oldStore = tmpDir(t);
  const newStore = tmpDir(t);
  const oldTasks = await oldModule("tasks.js");
  const oldBoardStore = await oldModule("store.js");
  const newTasks = await newModule("tasks/index.js");
  const newBoardStore = await newModule("store.js");
  const oldRun = await runTasks(oldTasks.TaskService, oldBoardStore.BoardStore, oldStore, base);
  const newRun = await runTasks(newTasks.TaskService, newBoardStore.BoardStore, newStore, base);
  assert.deepEqual(newRun, toReviewModel(oldRun));
  assert.equal(newRun.final.status, "review");
  assert.equal(newRun.bound.session_id, "ses-eq");
  cases += 1;
});

test("equivalence: compared case count", { skip: !HAVE_OLD && "pre-split tree not found" }, () => {
  assert.ok(cases >= 13, `expected at least 13 compared cases, got ${cases}`);
  console.log(`equivalence: ${cases} cases compared against the pre-split tree`);
});
