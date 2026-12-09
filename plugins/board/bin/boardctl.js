#!/usr/bin/env node
// boardctl: root-authorized operator CLI over the board store.
//
// Machine surface for the Python sidecar (orchestrator/board.py), never an
// agent tool: it performs no session checks, so it must not be exposed on the
// tool surface. Every write goes through BoardStore.withLock; nothing touches
// board files outside that lock.
//
//   task-create --root R --title T --brief-file P [--files G...] [--deps d...] [--agent A]
//   post --to ALL --type RESULT --body-file P [--task T] [--root R]
//   verdict --task T --decision done|rework --evidence P [--root R]
//   read --since ID --json [--root R] [--limit N]
//
// Common: --board-dir D (default $OPENCODE_BOARD_DIR or the board home).
// Prints one JSON object on stdout; exit 0 ok, 1 failure, 2 usage.

import fs from "node:fs";
import path from "node:path";

import { BoardStore } from "../src/store.js";
import { TaskService } from "../src/tasks/index.js";
import { MSG_TYPES } from "../src/tasks/rules.js";
import { headerFor, worktreeIdFor } from "../src/ids.js";
import { join, newId, normalizeBoard } from "../src/tools/context.js";

const USAGE = `boardctl: root-authorized operator surface for the board store.

  task-create --root R --title T --brief-file P [--files G...] [--deps d...] [--agent A]
  post --to ALL --type RESULT --body-file P [--task T] [--root R]
  verdict --task T --decision done|rework --evidence P [--root R]
  read --since ID --json [--root R] [--limit N]

Common options: --board-dir D, --root R, --help
`;

class CliError extends Error {
  constructor(message, code = 1) {
    super(message);
    this.code = code;
  }
}

const MULTI = new Set(["files", "deps"]);
const BOOL = new Set(["json", "help"]);
const KNOWN = new Set([
  "root",
  "title",
  "brief-file",
  "files",
  "deps",
  "agent",
  "to",
  "type",
  "body-file",
  "task",
  "decision",
  "evidence",
  "since",
  "limit",
  "board-dir",
  "json",
  "help",
]);

function parseArgv(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (!arg.startsWith("--")) {
      out._.push(arg);
      continue;
    }
    const key = arg.slice(2);
    if (!KNOWN.has(key)) throw new CliError(`unknown option --${key}`, 2);
    if (BOOL.has(key)) {
      out[key] = true;
    } else if (MULTI.has(key)) {
      const values = [];
      while (i + 1 < argv.length && !argv[i + 1].startsWith("--")) values.push(argv[++i]);
      out[key] = values;
    } else {
      if (i + 1 >= argv.length) throw new CliError(`missing value for --${key}`, 2);
      out[key] = argv[++i];
    }
  }
  return out;
}

function str(value) {
  return value == null ? "" : String(value).trim();
}

function readInputFile(file, flag) {
  if (!file) throw new CliError(`--${flag} is required`, 2);
  try {
    return fs.readFileSync(file, "utf8");
  } catch {
    throw new CliError(`cannot read --${flag}: ${file}`, 2);
  }
}

function makeStore(opts) {
  const dir = str(opts["board-dir"]) || process.env.OPENCODE_BOARD_DIR || undefined;
  return new BoardStore(dir ? { dir } : {});
}

// Roots that have any board state in the store directory.
function listRoots(store) {
  let names = [];
  try {
    names = fs.readdirSync(store.dir);
  } catch {
    return [];
  }
  const roots = new Set();
  for (const name of names) {
    if (name.endsWith(".tasks.json")) roots.add(name.slice(0, -".tasks.json".length));
    else if (name.endsWith(".json") && name !== "bind.json") roots.add(name.slice(0, -".json".length));
  }
  return [...roots].filter(Boolean).sort();
}

function findTaskRoot(store, taskId) {
  for (const root of listRoots(store)) {
    try {
      if (store.readTasks(root).tasks[taskId]) return root;
    } catch {
      /* unreadable root: next */
    }
  }
  return null;
}

// Explicit --root wins, then the root owning --task, then the only root in the
// store, then the env root. Ambiguity is an error, never a guess.
function rootFor(store, opts, taskId = null) {
  const explicit = str(opts.root);
  if (explicit) return explicit;
  if (taskId) {
    const owner = findTaskRoot(store, taskId);
    if (owner) return owner;
  }
  const roots = listRoots(store);
  if (roots.length === 1) return roots[0];
  const envRoot = str(process.env.OPENCODE_BOARD_ROOT);
  if (envRoot) return envRoot;
  if (roots.length === 0) return "default";
  throw new CliError(`--root is required: the board has ${roots.length} roots (${roots.join(", ")})`, 2);
}

async function taskCreate(opts, store, tasks) {
  const root = str(opts.root);
  if (!root) throw new CliError("--root is required", 2);
  const title = str(opts.title);
  if (!title) throw new CliError("--title is required", 2);
  const briefFile = str(opts["brief-file"]);
  if (!briefFile) throw new CliError("--brief-file is required", 2);
  if (!fs.existsSync(briefFile)) throw new CliError(`brief file not found: ${briefFile}`, 2);
  const files = (opts.files || []).map(String).filter(Boolean);
  const deps = (opts.deps || [])
    .flatMap((value) => String(value).split(","))
    .map((value) => value.trim())
    .filter(Boolean);
  const task = await tasks.create(root, {
    title,
    deps,
    brief: path.resolve(briefFile),
    agent: str(opts.agent) || "worker",
    files_touched: files,
    created_by: "boardctl",
  });
  const worktreeId = (task.worktree && task.worktree.id) || worktreeIdFor(task.id);
  return {
    ok: true,
    task_id: task.id,
    worktree_id: worktreeId,
    header: task.header || headerFor(task.id, worktreeId),
    status: task.status,
    brief: task.brief,
  };
}

async function post(opts, store, tasks) {
  const to = str(opts.to);
  if (!to) throw new CliError("--to is required", 2);
  const type = str(opts.type) || "INFO";
  if (!MSG_TYPES.includes(type)) throw new CliError(`--type must be one of ${MSG_TYPES.join(", ")}`, 2);
  const body = readInputFile(str(opts["body-file"]), "body-file").trim();
  if (!body) throw new CliError("body file is empty", 2);
  const taskId = str(opts.task) || null;
  const root = rootFor(store, opts, taskId);

  const message = await store.withLock(root, async () => {
    const board = normalizeBoard(store.readBoard(root), root);
    const seq = board.next_seq;
    const msg = {
      id: newId(seq),
      seq,
      from: "main",
      to,
      type,
      body,
      reply_to: null,
      ts: Date.now(),
    };
    if (taskId) msg.task_id = taskId;
    board.next_seq = seq + 1;
    board.messages.push(msg);
    join(board, "main");
    store.writeBoard(root, board);
    return msg;
  });

  if (taskId) {
    try {
      await tasks.addPost(root, taskId, { type, seq: message.seq, at: message.ts });
    } catch {
      /* progress bookkeeping is best-effort, like board_post */
    }
  }
  return {
    ok: true,
    id: message.id,
    seq: message.seq,
    from: message.from,
    to: message.to,
    type: message.type,
    ...(taskId ? { task_id: taskId } : {}),
  };
}

async function verdict(opts, store, tasks) {
  const taskId = str(opts.task);
  if (!taskId) throw new CliError("--task is required", 2);
  const decision = str(opts.decision);
  if (decision !== "done" && decision !== "rework")
    throw new CliError("--decision must be 'done' or 'rework'", 2);
  const evidence = readInputFile(str(opts.evidence), "evidence").trim();
  if (!evidence) throw new CliError("evidence file is empty", 2);
  const root = rootFor(store, opts, taskId);
  const task = tasks.get(root, taskId);
  if (!task) throw new CliError(`unknown task '${taskId}'`);
  if (task.status !== "review") throw new CliError(`task '${taskId}' is ${task.status}, not review`);

  let next;
  if (decision === "done") {
    next = await tasks.transition(root, taskId, "done", {
      evidence,
      ended_at: Date.now(),
      last_verdict: "done",
      review_state: "none",
      reviewer_session_id: null,
      review_deadline_at: null,
    });
    try {
      await tasks.promoteReady(root);
    } catch {
      /* best effort */
    }
  } else {
    next = await tasks.transition(root, taskId, "ready", {
      evidence,
      last_verdict: "rework",
      review_state: "rework",
      reviewer_session_id: null,
      review_deadline_at: null,
      review_round: (Number(task.review_round) || 0) + 1,
      session_id: null,
    });
  }
  return { ok: true, task_id: taskId, status: next.status, last_verdict: next.last_verdict };
}

function formatMessage(msg) {
  const first = String(msg.body || "").split(/\r?\n/)[0];
  return `#${msg.seq} ${msg.id} ${msg.from} -> ${msg.to} [${msg.type}] ${first}`;
}

async function read(opts, store, tasks) {
  const root = rootFor(store, opts, null);
  const board = store.readBoard(root);
  let start = 0;
  if (opts.since) {
    const index = board.messages.findIndex((msg) => msg.id === opts.since);
    start = index >= 0 ? index + 1 : 0;
  }
  let limit = Number(opts.limit != null ? opts.limit : 50);
  if (!Number.isFinite(limit)) limit = 50;
  limit = Math.max(1, Math.min(500, Math.floor(limit)));
  const messages = board.messages.slice(start, start + limit);
  const hasMore = start + messages.length < board.messages.length;
  const cursor = messages.length
    ? messages[messages.length - 1].id
    : board.messages.length
      ? board.messages[board.messages.length - 1].id
      : null;
  let taskSummary = [];
  try {
    taskSummary = tasks.list(root, {}).map((task) => ({
      id: task.id,
      status: task.status,
      agent: task.agent,
    }));
  } catch {
    taskSummary = [];
  }
  const payload = {
    ok: true,
    root,
    messages,
    cursor,
    hasMore,
    participants: board.participants,
    tasks: taskSummary,
  };
  if (opts.json) return payload;
  const lines = messages.map(formatMessage);
  process.stdout.write((lines.length ? lines.join("\n") : "(no messages)") + "\n");
  return null;
}

async function dispatch(argv) {
  const opts = parseArgv(argv);
  const command = opts._[0];
  if (!command || opts.help || command === "help") {
    process.stdout.write(USAGE);
    return null;
  }
  const store = makeStore(opts);
  const tasks = new TaskService({ store, config: {} });
  switch (command) {
    case "task-create":
      return taskCreate(opts, store, tasks);
    case "post":
      return post(opts, store, tasks);
    case "verdict":
      return verdict(opts, store, tasks);
    case "read":
      return read(opts, store, tasks);
    default:
      throw new CliError(`unknown subcommand '${command}'`, 2);
  }
}

try {
  const payload = await dispatch(process.argv.slice(2));
  if (payload) process.stdout.write(JSON.stringify(payload) + "\n");
} catch (err) {
  const message = err && err.message ? err.message : String(err);
  process.stdout.write(JSON.stringify({ ok: false, error: message }) + "\n");
  process.exitCode = err instanceof CliError ? err.code : 1;
}
