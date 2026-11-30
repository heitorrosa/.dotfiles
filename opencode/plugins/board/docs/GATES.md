# Gates

Two stateful guards live above the tool surface. They are independent modules
(`src/gates/review-gate.js`, `src/gates/status-gate.js`) so each state machine is small and
tested in isolation. Both are keyed by session id and both fail open on internal
error.

| Gate | Question | Refusal |
| --- | --- | --- |
| Review | Did a finished reviewer get a verdict? | `[board] REVIEW REQUIRED: ...` |
| Status | Has a mutating worker reported recently? | `[board] STATUS REQUIRED: ...` |

---

## Review gate

`createReviewGate({ log })` keeps `Map<sessionID, Set<taskID>>` of review debt:
the reviewer tasks a session is responsible for resolving.

### How debt is created

Debt is added when a wake message matches:

```
/\[board\] (?:REVIEW READY|REVIEWER DONE) ([A-Za-z0-9_-]+)/
```

`reviewWakeText` (in `src/gates/review-policy.js`) produces those texts:

- `[board] REVIEWER DONE <id> for <review_of>. Post a verdict.`
- `[board] REVIEW READY <id> mode=self ...`
- `[board] REVIEW READY <id> mode=subagent. Create a reviewer task with
  parent_task_id=<id>.`

So the gate only arms when the session is actually told a review is pending; a
task that merely reaches `review` does not silently block anyone.

### Read allowlist

While debt is outstanding, every tool **not** on this list is blocked:

```
read, execute, grep, glob, list, board_read, board_digest, board_verdict,
board_task_create, board_task_attach, board_task_cancel, board_task_resume,
board_attach, board_post, session_read, session_metrics, session_list
```

The list is exactly the set needed to clear debt plus read-only inspection.
Anything that would mutate the workspace (`edit`, `write`, `patch`, `shell`, …)
is refused.

### Transition

```
            wake text matches NOTE_RE
  none ─────────────────────────────────▶ pending
   ▲                                          │
   │   board_verdict | board_task_cancel      │ any other tool
   │   board_task_resume | board_task_create  │ (not allowlisted)
   └──────────────────────────────────────────┘  → ToolError refusal
```

On `afterTool` with `status === "completed"`, the gate clears the key derived
from the call:

- `board_task_create` → `input.parent_task_id`
- `board_verdict` / `board_task_cancel` / `board_task_resume` → `input.task_id`

`argValue` reads `event.input`, `event.args`, or `event.arguments`, including
nested shapes, so host differences do not break clearing.

### Deadlock rules

- The session can always read and always call `board_post`, so it can ask for
  help even while blocked.
- It can always create a reviewer task, cancel, resume, or post a verdict —
  the four ways to discharge debt.
- Because debt is keyed per session and cleared by task id, creating a
  reviewer task clears the parent; the reviewer's own debt arms separately when
  its wake text arrives.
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

Both gates run in `execute.before`, review first. A session can be in review
debt and status debt at once; review wins because it is checked first. Since the
review allowlist includes `board_post`, clearing one does not require passing
the other. Neither gate mutates task status.

## Test invariants

The gate tests encode the contract:

- Review debt arms only from the `[board] REVIEW READY|REVIEWER DONE` note.
- A non-allowlisted tool is refused with the task ids in the message.
- `board_verdict`, `board_task_create(parent_task_id)`, cancel, and resume clear
  debt.
- Status counts only real work, never `board_*`, `subagent`, or `NO_COUNT`
  reads.
- The block fires at `cadence_block_calls`/`cadence_block_ms`, not before.
- A real board post resets the cadence, including `ALL` with no `task_id`.
- Two sessions keep independent counters.
- Terminal statuses (`review`/`done`/…) bypass the status gate.

See [Testing](TESTING.md) for how to run them.
