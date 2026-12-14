# Architecture

The board is a single OpenCode plugin composed of small, mostly pure services
wired together by `src/index.js`. This document describes the current module
split and the boundaries between modules.

## Design constraints

- **File-backed.** All shared state is JSON under the board directory. Any
  session, including a different OpenCode process, can read and write it.
- **One writer at a time.** Writes are serialized with a directory mutex
  (`<root>.lock`) and atomic rename (`writeJsonAtomic`).
- **Fail open.** Hook failures are logged and swallowed so a broken board can
  never wedge a session. Only explicit `ToolError` refusals block a tool.
- **No daemon.** A single `setInterval(1000)` tick inside the host process
  drives promotion, liveness, and pending nudges.
- **Stable prompt prefix.** The board block injected into context contains only
  identity (`task`, `worktree`, `root`) so it does not invalidate the prompt
  cache on every seq bump.

## Module graph

```
src/index.js          Plugin entry: loadConfig, BoardStore, worktrees,
                      TaskService, admission, liveness, scheduler, wake(),
                      registerTools, registerHooks, scheduler.start, disposer.
   ├── config.js       loadConfig(ctx): DEFAULT_CONFIG + config.json + ctx.options.
   ├── store.js        BoardStore: paths, JSON IO, lock, bind, normalize.
   ├── tasks/index.js   TaskService: create/claim/admit/attach/transition/release.
   ├── worktrees.js    createWorktrees: git/shadow/read/direct surfaces.
   ├── ids.js          taskId / worktreeIdFor / headerFor / parseHeader / sanitize.
   ├── admission/index.js beforeTool/afterTool for the `subagent` tool.
   ├── liveness/index.js Event ingest, flags, nudges, snapshots, escalations.
   ├── scheduler.js    Tick loop: promote, liveness.tick, pendingNudge.
   ├── metrics.js      Board/task metrics and dependency-free table render.
   ├── digest.js       Board block, nudge line, conversation digest.
   ├── host/binding.js  Root/canonicalBasis/permissions/autoAttachSession/postAutoAck.
   ├── hooks.js        registerHooks: execute.before, execute.after, context,
   │                   event stream; returns { registrations, abort }.
   ├── gates/review-gate.js  Review state machine (block until verdict).
   ├── gates/review-policy.js normalizeReview, pendingReviewsFor (review debt derived from task state), reviewWakeText.
   ├── gates/status-gate.js  Status cadence state machine.
   ├── tools.js        Barrel (11 lines): named re-exports of tools/* and
   │                   host/binding/ids helpers; exports registerTools.
   └── tools/
        index.js       registerTools orchestrator + board_post rate limit.
        board.js       board_attach, board_post, board_read, board_reset.
        tasks.js       board_task_create, board_task_claim, board_task_attach,
                       board_task_list, board_task_resume, board_task_cancel,
                       board_verdict.
        metrics.js     board_task_metrics.
        worktrees.js   board_worktree_remove.
        digest.js      board_digest.
        context.js     resolveRoot/rootCache, header and bind IO helpers.
        render.js      Table/tree/JSON rendering + metrics API.
```

## Ownership boundaries

| Module | Owns | Must not |
| --- | --- | --- |
| `index.js` | Wiring, lifecycle, disposer, wake | Business rules |
| `config.js` | Merge/validate config | Read board state |
| `store.js` | Paths, atomic IO, lock, bind | Decide task transitions |
| `tasks/index.js` | Task records and transitions | Touch worktrees' internals |
| `worktrees.js` | Worktree create/remove/shadow | Know about tasks |
| `admission/index.js` | Dispatch admission for `subagent` | Post messages |
| `liveness/index.js` | Session event interpretation, flags, nudges | Mutate config |
| `scheduler.js` | Periodic promotion/nudging | Own liveness logic |
| `hooks.js` | Hook registration + ordering | Own gate decisions |
| `host/binding.js` | Root/canonical/permissions/attach/ACK | Render digests |
| `gates/review-gate.js` | Per-session review debt | Decide a verdict |
| `gates/status-gate.js` | Per-session cadence debt | Decide task status |
| `tools.js` | Barrel re-exports only | Contain behavior |
| `tools/*.js` | One tool group per file | Own hook wiring |
| `digest.js` | Prompt-facing text | Read files |

`src/tools.js` is a compatibility barrel of named re-exports; handlers live in
`src/tools/*.js`. `src/hooks.js` owns all hook registrations and returns
`{ registrations, abort }`; `src/index.js` calls `registerHooks` and only wires
the services. The gate/policy modules (`gates/review-gate.js`, `gates/review-policy.js`,
`gates/status-gate.js`) stay separate because they are stateful and independently
tested.

## Request lifecycle

A tool call passes through the hooks in a fixed order. The full sequence is in
[Hooks](HOOKS.md); the architectural view is:

1. **execute.before** — review gate, then pending-attach handling, then
   admission (for `subagent`), then status gate. Any refusal throws `ToolError`
   and the tool never runs.
2. **Tool body** — `registerTools` handlers read/write the board and tasks under
   the lock. A successful call returns a JSON object (except `board_read` and
   `board_digest`, which return structured text/objects).
3. **execute.after** — review gate cleanup, admission post-attach seeding,
   legacy activity notice, status gate nudge footer.

The `context` hook runs on every context assembly: it resolves the session's
root, seeds liveness identity, and injects a stable `<board>` block.

The event subscription feeds `liveness.ingest` with session and worktree events;
the scheduler tick calls `liveness.tick` once per second.

## State files and their writers

| Path | Writer | Reader |
| --- | --- | --- |
| `<root>.json` | `tools/board.js` via `store.writeBoard`; `host/binding.js` ACK | `board_read`, `board_post`, digest |
| `<root>.tasks.json` | `tasks/index.js` via `store.writeTasks` | every tool, scheduler, liveness |
| `<root>.metrics/<task>.json` | `liveness.persist` | metrics tools, diagnostics |
| `<root>.lock` | `store.withLock` | all mutators |
| `bind.json` | `host/binding.js` and `tools/board.js` | root resolution, `isCallerAuthorized` |
| `briefs/<root>/<task>.md` | `board_task_create` | humans, admission, attach |
| `shadow/<project>.git` | `worktrees.createShadow` | git worktree operations |

`<root>.json` and `<root>.tasks.json` are independent files written under the
same lock. This is not a transaction across files; a crash between writes can
leave the board ahead of the task queue (for example a posted `RESULT` before
the task moved to `review`). Readers tolerate this because tasks are the source
of truth for status and the board is the source of truth for messages.

## Concurrency

- **Cross-process:** `store.withLock(root, fn)` creates `<root>.lock` with
  `fs.mkdir`. It retries every 20 ms up to 250 times (~5 s). A lock older than
  10 s is treated as stale and taken over. Exhaustion throws
  `ELOCKED: lock busy for root '<root>'`.
- **Within a process:** services default to `Date.now()`; tests inject a clock.
  Each hook may run concurrently for different sessions. The gate state maps are
  keyed by session id, so two sessions do not share debt.
- **Scheduler:** `tick()` has a `running` guard so overlapping ticks cannot
  promote twice. `start()` installs `setInterval(1000).unref()` so the timer
  never holds the process open.
- **Atomic writes:** `writeJsonAtomic` writes a `.tmp` sibling and renames it
  over the target. Leftover `.tmp` files can appear after a crash; they are
  ignored by readers.

## Disposer and watcher implications

OpenCode can reload plugins without restarting the process. On setup the plugin
looks for `globalThis["__opencode_board_plugin_disposer"]`, awaits the previous
disposer if present, then installs its own. The disposer:

- stops the scheduler tick,
- aborts the event subscription loop's `AbortController` via `hooks.abort()`,
- stops liveness,
- disposes the status gate and every registration returned by `registerHooks`.

Because the board dir and `bind.json` survive a reload, a restarted plugin sees
the same roots. In-memory caches (`rootCache`, admission pending map, gate state
maps, `digestCache`, `knownRoots`) are lost, so a reload re-derives them lazily.
A worker session that was mid-attach may need its `board_task_attach` fallback;
the tools are idempotent.

Watchers must not assume a board block is present: on reload the first context
assembly re-seeds it from disk. Anything that must persist across reloads —
task status, messages, bindings, briefs — is already on disk.

## Wake delivery

A board message that must reach another session is delivered by `wake()` in
`src/index.js:149-165`: it resolves the target session id, rate-limits to one
wake per session per 60 s (`src/index.js:153-155`), and hands the text to
`deliverWake` from `src/wake.js`.

Delivery is **synthetic-first**. `wakeAttempts` (`src/wake.js:21-42`) builds an
ordered list of attempts:

1. `session.synthetic` when the host exposes it (`src/wake.js:24-34`), called
   with `delivery: "queue"`, `resume: true` and
   `metadata: { board: true, kind }`. `session.synthetic` starts the agent by
   default (`resume` defaults true; it does not start a turn only with
   `resume: false` or a staged revert), so this is the preferred delivery.
2. Prompt fallback for older hosts (`src/wake.js:35-40`): the flat
   `prompt({ sessionID, text })` shape, then the nested
   `prompt({ sessionID, prompt: { text } })` shape.

`deliverWake` (`src/wake.js:45-55`) tries each attempt in order and stops at
the first that resolves; failures are logged and the next shape is tried. The
`kind` tag (`review`, `stall`, `debt`, `admission`, `pending`, `direct`) is
derived by `wakeKind` from the rendered text (`src/wake.js:9-17`), so callers
keep their `wake(target, text)` signature.

Docs source: <https://opencode.ai/docs/build/api> (`session.synthetic` starts
the agent unless `resume` is `false`).

## Failure modes

- **Lock exhaustion** → `ELOCKED`, surfaced as a tool error; retry.
- **Corrupt JSON** → `readJson` returns the normalized default (`{root,
  next_seq:1, messages:[]}`), so a truncated file degrades to an empty board
  rather than throwing.
- **Missing task on attach** → `board_task_attach` validates the header and
  refuses; the router must fix the header.
- **Hook exception outside a `ToolError`** → logged and ignored (fail open).
- **Stalled worker** → liveness transitions the task to `stalled` and posts an
  `ASK` to `main`; the router resumes or cancels.
