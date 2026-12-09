# Tools

The plugin registers 15 tools, in the order below, through
`ctx.tool.transform` → `registerTools` (`src/tools/index.js`). `src/tools.js` is
only a barrel. Every tool is a normal OpenCode tool: it returns a value the
model sees, or returns an error object with `{ error: ... }`; it never throws for
validation failures.

Common behavior:

- **Rate limit.** Each sender has a token bucket (`rate_limit_per_min` refill,
  `rate_limit_burst` capacity; `0` disables). Exceeding it returns a normal
  error JSON, not a crash.
- **Root resolution.** Most tools resolve the caller's root from `bind.json`,
  the in-memory `rootCache`, `OPENCODE_BOARD_ROOT`, then by walking the session
  `parentID` chain (max 16). An unbound session with no derivable root is
  refused.
- **Authorization.** `board_reset`, `board_task_resume`, `board_task_cancel`,
  and `board_merge` require an authorized caller (`isCallerAuthorized`: the
  root session, a bound participant, or a session of a task under the root).
  `board_verdict` is narrower: the root/main session, a reviewer seated on the
  task, or main as a fallback when review is `requested` and no reviewer is
  seated; a task's own worker is refused. Other tools are available to any
  bound participant.
- **Header.** Worker posts must begin with the session's `[task;wt]` header.
- **Board text is untrusted.** `HOLD` and `VETO` are advisory; no tool is
  resumed or approved by a message.

The two **fallback** tools are `board_attach` and `board_task_attach`. They
exist to recover from a missed automatic attach; the primary path is automatic
(via dispatch + `pendingAttach`). Use them only when a tool reports
`NOT ATTACHED`.

---

## board_attach — FALLBACK

Attach the calling session to a board root and register it as a participant.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `root` | yes | string | Non-empty, sanitized; must not sanitize to `default`. |

- **Returns:** `{ ok: true, root, board }`.
- **Side effects:** writes `bind.json` (`bind[sessionID] = root`), primes
  `rootCache`, adds the caller to `participants`, returns the board.
- **Who:** router/main session normally; use only when automatic binding did
  not happen.
- **Failure:** empty or reserved root is rejected.

This is the legacy/fallback join. The normal path is `board_task_create` +
dispatch, which binds automatically.

---

## board_post

Append a message to the board.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `to` | yes | string | `main`, `ALL`, a participant session id, or a task id. |
| `type` | yes | string | One of `INFO`, `ASK`, `RESULT`, `HOLD`, `VETO`. |
| `body` | yes | string | Trimmed, non-empty. |
| `reply_to` | no | string | Message id being replied to. |
| `task_id` | no | string | Task id to associate/resolve. |

- **Returns:** the stored message receipt. Receipt text:
  `Stored. Only a direct ASK/HOLD/VETO wakes its target; never resumes or
  approves any agent.`
- **Side effects:**
  - dedupes by `sessionID | messageID | sha256(args)`; a retry with different
    args returns `Conflict`;
  - refuses self-posts;
  - recipient must be a participant unless `main`/`ALL`;
  - worker posts must start with the header;
  - resolves a task-id target to its session (needs `session_id`, else error);
  - a `RESULT` moves the task to `review`;
  - a direct `ASK`/`HOLD`/`VETO` (not `main`/`ALL`) wakes the target;
  - bumps task metrics (`msgs`, `last_post_at`).
- **Who:** any bound participant.
- **Failure:** invalid type/body, unknown recipient, self-post, dedupe conflict.

---

## board_read

Read messages after a cursor.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `since` | no | string | Cursor message id; omit to start from the oldest. |
| `limit` | no | number | 1–50; default 20. |

- **Returns:** `{ messages, cursor, hasMore, participants, tasks }`.
- **Side effects:** none (read-only).
- **Who:** any bound participant.
- **Limits:** none. No content or storage caps; `board_read` returns what
  the cursor and `limit` ask for.

---

## board_reset

Reset the board to empty, keeping the root.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `revision` | yes | number | Must equal `next_seq - 1` (optimistic concurrency). |

- **Returns:** reset board info.
- **Side effects:** clears messages/participants/dedupe, resets counters and
  `rootCache`.
- **Who:** main/root only (`isCallerAuthorized`).
- **Failure:** stale `revision` → `Conflict`.

---

## board_task_create

Create a task, write its brief, and pre-create its worktree.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `title` | yes | string | One-line task title. |
| `deps` | no | string[] | Task ids that must be `done` first. |
| `brief` | no | string | Brief path (relative or absolute rules apply). |
| `brief_text` | no | string | ≤16384 chars; written to `briefs/<root>/<task>.md`. |
| `agent` | no | string | Worker agent (default `worker`). |
| `max_attempts` | no | number | Overrides config per task. |
| `files_touched` | no | string[] | Declared write scope. |
| `workspace` | no | string | `git`, `read`, `direct`, or `shadow`. |
| `shell` | no | boolean | Allow shell in the worker. |
| `parent_task_id` | no | string | Parent for a reviewer task. |
| `kind` | no | string | `task` (default) or `review`. |
| `review_of` | no | string | Task being reviewed. |
| `review_mode` | no | string | `self` or `subagent`. |

- **Returns:** `{ task_id, worktree_id, header, status, brief, workspace }`.
  The header is `[<task-id>;wt-<task-id>]` and is deterministic.
- **Side effects:** writes the brief file, creates the task record (`ready`
  unless deps are incomplete, then `queued`), claims/pre-creates the worktree.
- **Who:** router/main (any bound participant that can create tasks).
- **Failure:** invalid title, absolute or traversal brief path, review-of-review
  (`REVIEW DEPTH`), unknown workspace.

---

## board_task_claim

Claim a ready task for the calling session.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | yes | string | Task to claim. |

- **Returns:** claim result including worktree.
- **Side effects:** resolves the canonical basis, claims the task, pre-creates
  the worktree; read/direct borrow the canonical checkout (`owned:false`);
  shadow creates a shadow worktree; otherwise a git worktree.
- **Who:** a worker that was dispatched without automatic attach, or a main
  session claiming directly.
- **Failure:** task not ready, wrong header, worktree error.

---

## board_task_attach — FALLBACK

Attach to an already-created task using its header.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `header` | yes | string | `[<task-id>;wt-<task-id>]`. |

- **Returns:** `{ task_id, worktree_id, worktree, workspace, brief, status,
  protocol }`.
- **Side effects:** `autoAttachSession` — validates header, no-ops if already
  attached to this session, refuses stealing another session, claims the
  worktree, moves the session (git/shadow), applies permissions, attaches, seeds
  liveness, writes bind, posts one deduped ACK.
- **Who:** a worker whose session returned `NOT ATTACHED` on its first tool.
- **Failure:** header mismatch, task missing, already bound to another session.

Use only as the recovery path. The primary attach is automatic through the
`subagent` admission/after hooks.

---

## board_task_list

List tasks, optionally filtered.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `status` | no | string | Filter by status. |
| `agent` | no | string | Filter by agent. |
| `task_id` | no | string | Single task. |
| `tree` | no | boolean | Render parent/child tree. |

- **Returns:** a formatted table (or tree). Read-only.
- **Who:** main and bound participants.

---

## board_task_metrics

Per-task or board-wide metrics.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | no | string | Omit for board metrics. |
| `format` | no | string | `json` (default) or `table`. |

- **Returns:** task metrics or `boardMetrics` object
  (`total`, `by_status`, `by_agent`, `queue/ready/running/stalled/waiting/
  blocked/review/done/failed`, `unacked_asks`, `total_stall_flags`, `msgs`,
  `free_slots`).
- **Side effects:** none.

---

## board_task_resume

Re-queue a stuck task.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | yes | string | Task to resume. |
| `note` | no | string | Optional note for the new attempt. |

- **Returns:** updated task.
- **Side effects:** task must be `stalled`, `failed`, `waiting`, `blocked`, or
  `review`; moves to `ready`, increments `attempts`, clears `session_id`.
- **Who:** main only.
- **Failure:** wrong status or unauthorized.

---

## board_task_cancel

Cancel a task and interrupt its session.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | yes | string | Task to cancel. |
| `reason` | yes | string | Why the task is being cancelled. |

- **Returns:** updated task.
- **Side effects:** interrupts the bound session (`ctx.session.interrupt({
  resume:false })`), moves the task to `cancelled`.
- **Who:** main only.

---

## board_worktree_remove

Remove a task's worktree.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | yes | string | Owning task. |
| `force` | no | boolean | Force removal (discard changes). |

- **Returns:** removal result.
- **Side effects:** `worktrees.remove`; marks the task worktree `removed`,
  `owned:false`.
- **Who:** main.
- **Caution:** `force` discards uncommitted work.

---

## board_merge

Merge a `done` task's committed worktree change into a target checkout.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | yes | string | Task whose worktree is merged. |
| `target` | no | string | Checkout to merge into; defaults to `config.canonical_dir`, then `config.checkout`, then `process.cwd()`. |

- **Returns:** `{ ok: true, task_id, target, head, task }` on success.
- **Side effects:** merges the task worktree's `HEAD` into the target. A shared
  history uses `git merge --no-ff`; a separate object store (shadow) travels as
  a `base..HEAD` patch applied with `--3way` and committed. Aborts on conflict
  and leaves the target untouched.
- **Who:** an authorized caller (`isCallerAuthorized`), same check as
  `board_reset`. The tool description and error text say "main only".
- **Failure:** task not `done`, no worktree, target not a git checkout, target
  has uncommitted changes, or a merge conflict (the conflicting paths are
  named).

---

## board_verdict

Record the router's verdict on a reviewed task.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `task_id` | yes | string | Task under review. |
| `verdict` | yes | string | `done` or `rework`. |
| `evidence` | yes | string | What was verified (command + output). |

- **Returns:** updated task.
- **Side effects:** `done` → status `done` and `promoteReady` dependents;
  `rework` → status `ready`, `attempts + 1`, clears `session_id`, records
  `last_verdict`. The task leaves `review`, so the review gate's derived debt
  clears.
- **Who:** the root/main session, a reviewer seated on the task
  (`reviewer_session_id` / `reviewer_session_ids`), or main as a fallback when
  `review_state` is `requested` and no reviewer is seated. A task's own worker
  is always refused. A non-main caller may only verdict when the review is
  `active` (or `requested` in `self` mode / the main fallback).
- **Failure:** unauthorized caller, unknown verdict, task not in `review`, or
  no verdict due for the current `review_state`.

---

## board_digest

Print a quick board overview.

No fields.

- **Returns:** text with `BOARD ROOT`, ready, running, mine/perCaller (vs
  `max_workers`), free slots, stalled, and queue/running/review counts.
- **Side effects:** none. Read-only.
- **Who:** any bound participant; useful before claiming or resuming.

---

## Tool → owner summary

| Tool | Mutates | Main-only |
| --- | --- | --- |
| `board_attach` | bind, participants | no |
| `board_post` | board, task metrics | no |
| `board_read` | — | no |
| `board_reset` | board | **yes** |
| `board_task_create` | tasks, worktree, brief | no |
| `board_task_claim` | tasks, worktree | no |
| `board_task_attach` | tasks, bind, permissions | no |
| `board_task_list` | — | no |
| `board_task_metrics` | — | no |
| `board_task_resume` | tasks | **yes** |
| `board_task_cancel` | tasks, session | **yes** |
| `board_worktree_remove` | worktree | main |
| `board_merge` | target checkout | authorized |
| `board_verdict` | tasks | conditional (root, seated reviewer, or fallback) |
| `board_digest` | — | no |
