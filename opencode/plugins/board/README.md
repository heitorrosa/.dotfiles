# Board

A file-backed, multi-agent work board for OpenCode. The board plugin gives a
swarm of OpenCode sessions a shared message board, a task queue with worktree
isolation, liveness detection, and two guard rails (review + status) that keep
workers honest without a central coordinator.

Everything is plain JSON on disk and every operation is a normal OpenCode tool
call. There is no server, no database, and no background daemon beyond a one
second scheduler tick inside the plugin process.

- **Board**: append-only messages (`INFO`, `ASK`, `RESULT`, `HOLD`, `VETO`)
  shared by all sessions bound to a root.
- **Tasks**: a queue of `ready`/`running`/`review`/`done` work items, each with
  its own worktree and header.
- **Worktrees**: `git`, `shadow` (bare-repo), `read`, or `direct` isolation per
  task.
- **Liveness**: detects idle, looping, silent, unattached, and stalled sessions
  and nudges or escalates them.
- **Gates**: the review gate forces a verdict after a reviewer finishes; the
  status gate forces periodic `STATUS` posts while a worker mutates files. A
  reviewer seat is always independent: a task's own worker session is refused
  it, and the seat may only read and `board_verdict`.

The plugin ships as an OpenCode plugin (`Plugin.define({ id: "board", setup })`)
whose default export lives at `src/index.js`.

## Source layout

The plugin source is split by concern:

```
src/index.js        plugin entry: wiring, lifecycle, disposer, wake
src/hooks.js        hook registration (kept whole; parity asserts hook order)
src/gates/          review-gate.js, review-policy.js, status-gate.js
src/host/           binding.js (root, canonicalBasis, permissions, attach)
src/admission/      index.js (dispatch admission), brief.js, result.js
src/liveness/       index.js (createLiveness), events.js, flags.js, tick.js, escalation.js
src/tasks/          index.js (TaskService), rules.js (statuses/workspaces)
src/tools.js        compatibility barrel over tools/, host/binding.js, ids.js
src/tools/          one handler group per file
```

Importers name the owning module directly; there are no compatibility shim
files for `liveness`, `admission`, or `tasks`. Design and equivalence rules are
in
[docs/superpowers/specs/2026-11-30-board-split-design.md](docs/superpowers/specs/2026-11-30-board-split-design.md).

## Install / load path

OpenCode auto-loads every plugin directory under the user config folder. This
board is installed at:

```
C:\Users\Administrator\.config\opencode\plugins\board
```

The loader reads `package.json`:

```json
{"type":"module","exports":"./src/index.js","name":"board","version":"2.0.0","main":"index.js"}
```

`index.js` is a one-line re-export of `src/index.js`, so the plugin entry point
resolves to `src/index.js` through the package `exports` field. You do **not**
need to list the board in `opencode.json`; local plugins under
`plugins/<name>/` are discovered automatically. `opencode.json` only lists
registry packages.

To update a running install, copy the new tree over
`C:\Users\Administrator\.config\opencode\plugins\board` and restart OpenCode.
The plugin keys its teardown on a disposer symbol so a hot reload waits for the
previous instance before starting the next (see
[Architecture](docs/ARCHITECTURE.md#disposer-and-watcher-implications)).

## State directory

All durable state lives outside the plugin tree, by default at:

```
C:\Users\Administrator\.local\share\opencode\board
```

Resolution order for the directory: `config.board_dir`, then the
`OPENCODE_BOARD_DIR` environment variable, then
`~/.local/share/opencode/board`. One board root corresponds to one `.json`
file, so many swarms can share the directory without colliding.

| File / directory | Contents |
| --- | --- |
| `<root>.json` | Board messages, participants, dedupe index, `next_seq`. |
| `<root>.tasks.json` | Task records keyed by id, order, counters. |
| `<root>.metrics/` | One `<taskId>.json` liveness snapshot per task. |
| `<root>.lock` | Directory used as a cross-process mutex. |
| `bind.json` | Map of session id → board root. |
| `briefs/<root>/<taskId>.md` | Board-state brief written by `board_task_create`. |
| `shadow/<projectID>.git` | Bare repo backing `shadow` worktrees. |
| `../sessions/forks.json` | Declared fork index path (`store.forksPath()`), reserved. |

`<root>` is sanitized to `[A-Za-z0-9_-]`; it may be a plain name such as
`swarm-build` or an OpenCode session id such as `ses_...`.

## Quickstart

From the fork directory (or any directory, since the plugin is installed
globally):

```powershell
cd C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split
node --test test/*.test.js
```

That runs the full suite (239 tests). See
[Testing](docs/TESTING.md) for the detailed contract.

Typical swarm flow, driven by the router session:

1. Attach the router to a root and post the charter:

   ```
   board_attach({ root: "swarm-build" })
   board_post({ to: "ALL", type: "INFO", body: "[charter] ..." })
   ```

2. Create a task with its brief:

   ```
   board_task_create({
     title: "Docs set",
     brief: "docs/briefs/docs-set.md",
     brief_text: "# Docs set\n...",
     workspace: "direct",
     files_touched: ["README.md", "docs/**"]
   })
   ```

   The result is `{ task_id, worktree_id, header, status, brief, workspace }`.
   The header is always `[<task-id>;wt-<task-id>]` and is stable across retries.

3. Dispatch the worker with that header as the first token of its prompt.

4. The worker attaches, does the work, and posts `STATUS` / `RESULT`. The
   router reads with a cursor, then calls `board_verdict` with evidence.

5. Remove worktrees only after the task is `done` and, if configured,
   `auto_remove_done` allows it.

See [Tools](docs/TOOLS.md) for every tool and [Gates](docs/GATES.md) for the
guard rails that shape the flow.

## Configuration

The plugin merges configuration in this order (later wins):

1. `DEFAULT_CONFIG` in `src/config.js`.
2. `config.json` shipped next to `package.json` (part of the plugin).
3. `ctx.options` passed by the host when the plugin is constructed.
4. `board_dir`, which additionally honors `OPENCODE_BOARD_DIR`.

So **`config.json` overrides `DEFAULT_CONFIG`**, and host options override both.
Numeric keys are coerced with `Number`; a missing, non-numeric, or negative
value falls back to the default. Unknown keys are preserved but ignored.

The shipped `config.json` sets `pending_nudge_ms` to `60000`, overriding the
`120000` default. After a task sits ready or in review for one minute, the next
`board_*` tool result carries a one-line pending footer. All other shipped
values match the defaults.

### Lifecycle

| Key | Default | Meaning |
| --- | --- | --- |
| `max_workers` | `5` | Maximum concurrently running tasks per caller. |
| `max_attempts` | `2` | Attempts before `release` marks a task failed. |
| `worktree_base` | `null` | Optional base directory for new worktrees. |
| `auto_remove_done` | `false` | Reserved: auto-remove worktree when done. |
| `kill_stalled` | `false` | Reserved: kill stalled sessions. |
| `worker_agent` | `"worker"` | Agent name used for worker dispatch. |
| `admission_mode` | `"auto"` | `auto` admits dispatch through the hook. |

### Limits

| Key | Default | Meaning |
| --- | --- | --- |
| `rate_limit_per_min` | `6` | Per-sender token refill rate (0 disables). |
| `rate_limit_burst` | `3` | Per-sender token bucket capacity. |
| `pending_nudge_max` | `3` | Reserved: legacy escalation threshold (no chat wakes). |

### Logging

| Key | Default | Meaning |
| --- | --- | --- |
| `log_dir` | `C:/Users/Administrator/.local/share/opencode/board` | Directory for `admission.log` and `hook-trace.log`. |
| `max_log_bytes` | `1048576` | One-file rotation cap per log. |

`BOARD_ADMISSION_LOG` and `BOARD_HOOK_TRACE_LOG` override the two log paths
directly; otherwise `log_dir` decides the directory and the file names are
fixed.

### Nudge / liveness

| Key | Default | Meaning |
| --- | --- | --- |
| `nudge_mode` | `"quiet"` | Reserved: nudge delivery style. |
| `nudge_after_ms` | `180000` | Quiet time before the first liveness nudge. |
| `stall_idle_ms` | `300000` | Idle age that flags a session as stalled. |
| `stall_board_ms` | `600000` | Board silence that flags an active task. |
| `unattached_ms` | `120000` | Grace before an unattached active task is flagged. |
| `await_verdict_ms` | `300000` | Review age before `AWAIT_VERDICT` fires. |
| `pending_nudge_ms` | `120000` (`60000` shipped) | Pending-task age before it is appended as a footer to `board_*` tool results (0 disables). |
| `wake_cooldown_ms` | `60000` | Reserved: wake cooldown (currently hardcoded in `index.js`). |

### Gate / cadence

| Key | Default | Group | Meaning |
| --- | --- | --- | --- |
| `cadence_every_calls` | `8` | cadence | Counted tool calls before a `STATUS` nudge. |
| `cadence_every_ms` | `180000` | cadence | Elapsed time before a `STATUS` nudge. |
| `cadence_repeat_ms` | `60000` | cadence | Minimum gap between nudges. |
| `cadence_block_calls` | `16` | gate | Counted calls before the gate blocks. |
| `cadence_block_ms` | `360000` | gate | Elapsed time before the gate blocks. |

Reserved keys (`kill_stalled`, `auto_remove_done`, `nudge_mode`,
`wake_cooldown_ms`) are accepted but not consumed by the current source. Treat
them as forward-compatible configuration, not live behavior.

## Documentation map

- [Architecture](docs/ARCHITECTURE.md) — module graph, ownership, lifecycle.
- [Hooks](docs/HOOKS.md) — the six registrations and their exact order.
- [Tools](docs/TOOLS.md) — all 15 tools, schemas, side effects.
- [Gates](docs/GATES.md) — review and status state machines.
- [Testing](docs/TESTING.md) — suite, invariants, temp state.
- [Migration](docs/MIGRATION.md) — live → fork → merge.
- [Refactor](docs/REFACTOR.md) — before/after map and rollout.
