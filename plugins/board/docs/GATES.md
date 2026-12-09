# Gates

Two guards live above the tool surface. They are independent modules
(`src/gates/review-gate.js`, `src/gates/status-gate.js`) so each is small and
tested in isolation. The status gate keeps per-session state; the review gate is
stateless (it derives debt from task state on every call). Both fail open on
internal error.

| Gate | Question | Refusal |
| --- | --- | --- |
| Review | Did a finished reviewer get a verdict? | `[board] REVIEW REQUIRED: ...` |
| Status | Has a mutating worker reported recently? | `[board] STATUS REQUIRED: ...` |

---

## Review gate

`createReviewGate({ log })` returns `{ beforeTool, afterTool, pending }` and
keeps no memory map. Debt is recomputed from task state on each call by
`pendingReviewsFor(tasks, sessionId)` (`src/gates/review-policy.js`): a task is
pending debt when its status is `review` and `review_state` is `requested` or
`active`. `own` is the subset whose `session_id` is the caller.

The gate polices two actors, identified by the role the hook passes in
(`matchTask` in `src/hooks.js`: a task whose `session_id` matches is `worker`,
otherwise a seated reviewer is `reviewer`):

### Reviewer seat (`role === "reviewer"`)

A reviewer is read-scoped. These tools are refused with
`[board] REVIEWER SEAT: ...`:

```
edit, write, patch, shell, subagent, task,
board_task_create, board_task_resume, board_task_cancel
```

Everything else is allowed by this gate, including `board_read`,
`board_verdict`, `board_digest`, and the read/execute tools. The bound-role
matrix (`src/roles.js`) is narrower than the gate for the seat: it grants reads
plus `board_verdict` only, so `board_post`, `board_task_attach` (role
switching), `board_merge`, and `board_task_create` are refused there too. The
seat itself is refused to a task's own worker sessions (self-review): only an
independent session may review.

### Worker debt (`role === "worker"`)

When the caller's own task is parked in `review` with a pending
`review_state`, these tools are refused with
`[board] REVIEW REQUIRED: <ids>. ...`:

```
edit, write, patch, shell, subagent, task,
board_task_create, board_task_resume, board_task_cancel
```

This is a deny list, not an allowlist: any tool outside it (reads,
`board_post`, `board_verdict`, `board_read`, …) stays available, so the worker
can always report and can always discharge debt.

### Transition

There is no wake-text arming step. Debt exists exactly while the task is
`review` + `review_state` in `{requested, active}`:

```
task reaches review / review_state requested|active
        │
        ▼
   pending debt ── mutating tool ──▶ refusal
        │
        ▼
   board_verdict | cancel | resume | rework changes the task
        │
        ▼
   debt gone (derived, nothing to clear)
```

`afterTool` is a no-op: a successful verdict/cancel/resume already changed the
task, so the next `beforeTool` sees no debt. `pending()` is retained for legacy
callers and returns `[]`.

### Deadlock rules

- The session can always read and always call `board_post`, so it can ask for
  help even while blocked.
- It can always post a verdict, cancel, or resume — the ways to discharge debt.
- A refusal names the outstanding task ids so the model does not have to guess.

---

## Status gate

`createStatusGate({ config, log })` enforces a reporting cadence: a worker that
keeps mutating files must post `STATUS` periodically. Config keys:
`cadence_every_calls`, `cadence_every_ms`, `cadence_block_calls`,
`cadence_block_ms`, `cadence_repeat_ms`.

State per session:

```
{ calls, lastPostAt, lastNudgeAt, blocked, nudgeCalls, seenPostAt }
```

### What counts

`afterTool` increments `calls` only when all hold:

- tool does **not** start with `board_`,
- tool is not `subagent`,
- tool is not in `NO_COUNT = { read, grep, glob, list, read_shell }`.

So inspection and board traffic are free; real work and shell cost calls.

### Overdue detection

A nudge is due when:

```
calls >= cadence_every_calls  OR  (now - lastPostAt) >= cadence_every_ms
```

A block is due when (mutating tool, not already paid):

```
calls >= cadence_block_calls  OR  (now - lastPostAt) >= cadence_block_ms
```

### Block rule

`beforeTool` blocks only when:

- the session has a task,
- the task status is **not** in `NOT_BLOCKING = { review, done, cancelled,
  failed, stalled }`,
- the tool is in `MUTATING = { edit, write, patch, shell, subagent, task }`,
- and a block is due.

Refusal: `[board] STATUS REQUIRED: <id>. Post STATUS via board_post, then
continue.` Read tools and `board_post` are never blocked, so the session can
always clear the debt.

### Reset sources

Cadence resets when a post arrives. The gate tracks `last_post_at` **per task**,
so any session posting on that task resets it — a router's `STATUS` or a
worker's own post both count. `entryFor` detects that the task's
`last_post_at` advanced and resets the counters for that session.

Specially, a real `board_post` to `ALL` **with no `task_id`** also resets the
gate (covered by the test *real board_post to ALL with no task_id resets the
status gate*). This handles the common "broadcast a status" case.

### Nudge throttle

A nudge is emitted at most once per `cadence_repeat_ms` **and** only after at
least 4 additional counted calls since the last nudge, whichever is stricter.
After a nudge, `nudgeCalls` is recorded. Once the session posts, the counters
clear and the cycle restarts. Nudges are advisory footers, not refusals; the
block is the hard stop.

### Terminal bypass

`NOT_BLOCKING` is the terminal/review bypass. Once a task is `review` (awaiting
the router), `done`, `cancelled`, `failed`, or `stalled`, the status gate no
longer blocks — a reviewer session should not be forced to keep reporting.
The review gate takes over at that point.

---

## Interaction and ordering

Both gates run in `execute.before`, in this order: review gate, admission
(dispatch only, `subagent`/`task`), then status gate. A session can be in review
debt and status debt at once; review wins because it is checked first. The
review gate only blocks its deny list, which excludes `board_post`, so clearing
one does not require passing the other. Neither gate mutates task status.

## Test invariants

The gate tests encode the contract:

- Review debt is derived from `status === "review"` + `review_state` in
  `{requested, active}`; no wake text is involved.
- A mutating tool is refused with the task ids in the message; a read or
  `board_post` is not.
- `board_verdict`, cancel, and resume change the task, so the next call sees no
  debt.
- A reviewer seat is refused tree edits and task mutation, but may verdict.
- Status counts only real work, never `board_*`, `subagent`, or `NO_COUNT`
  reads.
- The block fires at `cadence_block_calls`/`cadence_block_ms`, not before.
- A real board post resets the cadence, including `ALL` with no `task_id`.
- Two sessions keep independent counters.
- Terminal statuses (`review`/`done`/…) bypass the status gate.

See [Testing](TESTING.md) for how to run them.
