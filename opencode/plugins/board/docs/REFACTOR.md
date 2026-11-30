# Refactor

This page records why the board was split and the before/after layout. The
refactor is behavior-preserving: the six hook surfaces, the 14 tools, the gates,
and the state format stay identical. Tests must remain green throughout.

> Update 2026-11-30: the last monoliths moved into folders. `src/tasks.js` is now
> `src/tasks/index.js` + `src/tasks/rules.js`, `src/admission.js` is
> `src/admission/`, and `src/liveness.js` is `src/liveness/`. `host/` and
> `gates/` were already split. The compatibility shim files are gone; see
> [the board-split design](superpowers/specs/2026-11-30-board-split-design.md).
> The "Before" table below is historical.

## Why split

Before the split the board was functionally complete but concentrated:

- `src/tools.js` mixed tool registration, root/bind resolution, worktree
  permissions, auto-attach/ACK, rendering, and metrics formatting.
- `src/index.js` mixed wiring with pseudo-business logic (root discovery, wake,
  notice text) and all six hook registrations.
- `src/liveness.js` is the single largest behavioral surface; it stays whole
  because its behavior is stateful and already tested.

The goal was locality: a change to tool binding should not require reading the
whole tool surface, and a change to hook order should be visible in one file.
Small modules are also cheaper to review and to bisect when a test regresses.

## Before (pre-refactor, historical only)

| File | Responsibility |
| --- | --- |
| `src/index.js` | Wiring + roots/wake/notice + six hooks + disposer |
| `src/tools.js` | All 14 tools + binding + perms + attach + render |
| `src/liveness.js` | Events, flags, nudges, snapshots, escalation |
| `src/tasks.js` | Task records and transitions |
| `src/admission.js` | Dispatch admission |
| `src/store.js` | IO, lock, bind, normalize |
| `src/metrics.js` | Metrics + table render |
| `src/worktrees.js` | Worktree surfaces |
| `src/digest.js` | Board block / nudge / conversation digest |
| `src/scheduler.js` | One-second tick |
| `src/gates/status-gate.js` | Status cadence |
| `src/config.js` | Config merge |
| `src/gates/review-gate.js` | Review debt |
| `src/gates/review-policy.js` | Review normalization + wake text |
| `src/ids.js` | Ids / header parsing |

## After (current tree)

```
src/index.js          setup/wiring only: build services, registerTools,
                      registerHooks, scheduler.start, dispose.
src/hooks.js          The four hook registrations (execute.before,
                      execute.after, context, event stream) and their exact
                      ordering; returns { registrations, abort }.
src/host/binding.js        Root resolution, canonical basis, worktree permissions,
                      autoAttachSession, postAutoAck.
src/tools.js          Barrel (11 lines): named re-exports of src/tools/* and
                      binding/ids helpers.
src/tools/index.js    registerTools orchestrator + shared deps + rate limit.
src/tools/context.js  resolveRoot / rootCache / identity helpers.
src/tools/board.js    board_attach, board_post, board_read, board_reset.
src/tools/tasks.js    board_task_create, board_task_claim, board_task_attach,
                      board_task_list, board_task_resume, board_task_cancel,
                      board_verdict.
src/tools/worktrees.js board_worktree_remove.
src/tools/render.js   renderTable, treeRows, output formatting.
src/tools/metrics.js  board_task_metrics formatting.
src/tools/digest.js   board_digest.
src/gates/review-gate.js    unchanged.
src/gates/status-gate.js    unchanged.
src/gates/review-policy.js  unchanged.
src/liveness/         Folder: events, flags, tick, escalation, index.
                      The old flat src/liveness.js is gone (second refactor).
src/admission/        Folder: brief, result, index.
                      The old flat src/admission.js is gone (second refactor).
src/tasks/            Folder: rules, index.
                      The old flat src/tasks.js is gone (second refactor).
design                docs/superpowers/specs/2026-11-30-board-split-design.md.
```

`src/liveness/`, `src/admission/`, and `src/tasks/` are now folders
(`index.js` plus per-concern modules); the old flat `src/liveness.js`,
`src/admission.js`, and `src/tasks.js` are gone (second refactor). Everything
else (`store.js`, `scheduler.js`, `config.js`, `ids.js`, `worktrees.js`,
`metrics.js`, `digest.js`) keeps its current name and role.

## Ownership moves

| Concern | Before | After |
| --- | --- | --- |
| Hook order | `index.js` | `hooks.js` |
| Root/bind/cache | `tools.js` | `binding.js` (+ `tools/context.js` re-export) |
| Worktree permissions | `tools.js` | `binding.js` |
| autoAttach / ACK dedupe | `tools.js` | `binding.js` |
| Tool orchestration | `tools.js` | `tools/index.js` |
| Board tools | `tools.js` | `tools/board.js` |
| Task tools | `tools.js` | `tools/tasks.js` |
| board_digest | `tools.js` | `tools/digest.js` |
| Tree/table render | `tools.js` | `tools/render.js` |

The split preserves the public surface: `src/tools.js` remains the import point,
re-exporting named symbols from `./tools/index.js`, `./tools/context.js`,
`./host/binding.js`, and `./ids.js` (no wildcard re-export), so `index.js` and the
tests do not change their imports.

## Non-goals

- **No behavior change.** Hook order, refusal messages, allowlists, thresholds,
  retry limits, and state file formats are frozen.
- **No state migration.** Existing `<root>.json` / `<root>.tasks.json` files load
  unchanged.
- **No new tools or config keys.** Reserved keys stay reserved.
- **No rewrite of `liveness.js`.** It is stateful and tested; splitting it now
  would add risk without moving a boundary.
- **No new dependencies.** The suite stays on `node:test`.
- **No change to the disposer contract** or the six registration surfaces.
- **No renames of gate modules.** They stay separate and independent.

## Rollout phases

1. **Branch and baseline.** Create the worktree, run
   `node --test test/*.test.js`, record the green count. Tag the commit.
2. **Extract `binding.js`.** Move root/canonical/permissions/attach/ACK out of
   `tools.js`. Keep `tools.js` importing from it. Run the suite; no test edits
   should be needed.
3. **Split `tools.js` into `tools/*`.** Move handlers by group, add the barrel.
   `index.js` still imports `./tools.js`. Run the suite.
4. **Extract `hooks.js`.** Move the hook registrations out of `index.js`; leave
   `index.js` as setup/wiring. Run the suite.
5. **Full verification.** `node --test test/*.test.js`, `node --check src/index.js`,
   and a smoke test (digest, read, create/dispatch/attach/verdict/cancel).
6. **Merge.** Follow [Migration](MIGRATION.md): backup, hash parity, copy,
   restart, smoke test, rollback plan ready.

Each phase ends green or is reverted as a unit. Because tests import modules
directly, moving a handler is a mechanical import change, not a behavioral one.

## Verification

```powershell
cd C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split
node --test test/*.test.js
node --check src/index.js
node --check src/tools.js
```

Acceptance for the refactor itself: the suite is green (currently `113/113`), no
placeholder TODO in source, and the hook order in `hooks.js` matches
[Hooks](HOOKS.md#executebefore--exact-order). See [Architecture](ARCHITECTURE.md#module-graph)
for the module graph and [Testing](TESTING.md) for the suite contract.
