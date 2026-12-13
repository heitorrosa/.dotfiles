# Board Subsystem: Audit and Ranked Improvement Plan

## Scope and sources

This document audits the board orchestration subsystem as it exists in live v2. The source material is the board audit lane, read-only, against the live copy at `C:/Users/Administrator/.config/opencode/plugins/board` and the fork at `C:/Users/Administrator/.local/share/opencode/swarm-refactor/board`.

The test suite could not be run in the read-only lane. Test counts quoted here come from `baseline.md`, the brief, `MERGE-REPORT.md` and `parity-report.md`, and those sources disagree. Some line numbers come from grep. A few module-internal claims rest on documentation plus source summaries rather than a line-by-line read.

Nothing below is invented. Where a fact could not be checked, the text says "Not verified".

## Capability map

All of the following are present in the live v2 board.

| Capability | Where it lives |
|---|---|
| Attach | `board_attach` in `tools/board.js`; `board_task_attach`; auto-attach via `hooks.js` `pendingAttach` plus `admission.takePendingForParent` |
| Tasks | create, claim, attach, list, metrics, resume, cancel in `src/tools/tasks.js` and `src/tasks/index.js` |
| Briefs | brief path and `brief_text` copied into the worktree, `admission/brief.js:28,46`, `tools/tasks.js:159` |
| Admission | `execute.before` gate, header required, `pendingDispatch` map, `admission/index.js` |
| Dependencies | `task.deps` plus `doneDeps`, `promoteReady`, `tasks/index.js`, `tasks/rules.js` |
| Worktrees | git, read, direct and shadow modes; `createShadow`/`applyShadow`/`removeShadow`, `worktrees.js:103-151` |
| Dispatch | subagent dispatch with the `[task;wt]` header |
| Verdicts | `board_verdict` with `done` or `rework`, `tools/tasks.js` |
| Review and status gates | `gates/review-gate.js`, `gates/status-gate.js`, state-derived |
| Resume and cancel | main-only via `isCallerAuthorized` |
| Metrics and digest | `metrics.js`, `digest.js` |
| Stall detection | `liveness/flags.js:11-26`, `liveness/tick.js:88-137` |
| Integration | worktree removal only, `tools/worktrees.js:5-28`; no merge or apply tool |

## Gaps versus the orchestration model

- Dispatch ids: only `task_id` and `worktree_id` plus an attempts counter. There is no per-attempt dispatch record.
- Task DAGs: dependencies are all-must-be-done. There are no edge types and no cycle detection. `parent_task_id` is metadata only, `tools/tasks.js:128`.
- Decision gates: binary `done|rework` only. There are no gate conditions and no typed gates.
- `worker_done` and heartbeat: reconciled by `session.idle` events plus heuristic RESULT parsing, `admission/result.js:8`. This is not a heartbeat.
- Worktree isolation: strong, via shadow worktrees.
- Cross-computer groups: absent. State is local files on one machine (`store.js`), and log paths are hard-coded to this Windows box.

## Sharp edges

- Verdict auth: `isCallerAuthorized` returns true for ANY session bound to a task, `store.js:224`. A worker can therefore authorize its own `board_verdict`, `tools/tasks.js:435-442`, even though `TOOLS.md` claims the tool is main/root-only.
- Process-global guard: `hooks.js:171-179`. A second instance silently no-ops with no log, so the whole board is dead for that load.
- Hard-coded log paths: `hooks.js:39-40`, `index.js:42`. Windows absolute paths, no rotation.
- Root refusal: `boardAttach` rejects `default`; auto-attach refuses when `sessionID === root`; `inheritRoot` is capped at 4 hops, `hooks.js:229-254`.
- Stale running state: only `session.idle` drives review. A finished envelope can stay `running`; there is no heartbeat.
- Lock: a `mkdir` mutex waits 5s then returns `ELOCKED`. The 10s stale takeover can steal from a legitimately slow writer, `store.js`.
- Doc drift: `GATES.md` describes a wake-text memory map, but `review-gate.js` derives from task state. Test counts disagree: baseline 86, brief 99, MERGE-REPORT/parity 108.
- Inert path: `scheduler pendingNudge` returns `[]`, `scheduler.js:63-95`.
- Rate limit: in-memory, lost on reload, `tools/index.js:35`.
- No merge or integration: `applyShadow` exists, `worktrees.js:139`, but no tool wires it.

## Ranked improvements

Ranked by impact against effort. Size is a rough estimate of the change.

| # | Improvement | Files and anchors | Size | Impact/Effort |
|---|---|---|---|---|
| 1 | Restrict `board_verdict` to root/main or the seated reviewer; stop treating `task.session_id` as root | `tools/tasks.js:435-442`, `store.js:224`; files `tools/tasks.js`, `store.js`, tests | S | High/Low |
| 2 | Replace the process-global no-op guard with per-root registries and log refusals | `hooks.js:171-179`; `hooks.js`, `index.js`, tests | M | High/Med |
| 3 | Configurable rotating log dir instead of hard-coded paths | `hooks.js:39-40`, `index.js:42` | S | Med/Low |
| 4 | Explicit integration/merge flow (`applyShadow` plus git merge/PR state) | `worktrees.js:139-145`, `tools/worktrees.js` | L | High/High |
| 5 | Heartbeat plus lifecycle reconciliation (`worker_done` from events, not idle only) | `liveness/tick.js:139`, `flags.js` | M | High/Med |
| 6 | DAG correctness: cycle detection, edge semantics, promote `parent_task_id` to a real edge | `tasks/index.js` create, `rules` `doneDeps` | M | Med/Low |
| 7 | Dispatch attempt records (id, started/ended, outcome) keyed to task | `tasks/index.js`, `metrics.js` | M | Med/Med |
| 8 | Cross-computer groups: pluggable shared store backend plus relative paths | `store.js`, `config.js` | XL | High/High |
| 9 | Lock lease with owner token/heartbeat instead of blind 10s takeover | `store.js` | S | Med/Med |
| 10 | Reconcile docs and test counts to one source of truth | `docs/GATES.md`, `README` | S | Med/Low |
| 11 | Surface stall flags and events in `board_digest`/metrics | `digest.js`, `metrics.js` | S | Med/Low |
| 12 | Remove or implement `pendingNudge` | `scheduler.js:63-95` | S | Low/Low |

## Proposed roadmap

This is a proposed order derived from the ranking above, not a set of new findings. Safety and correctness come first, then reliability, integration, scale and cleanup.

- Phase 1, Safety and correctness: item 1 (verdict authorization), item 6 (DAG correctness), item 9 (lock lease). These close the ways the board can accept a wrong state.
- Phase 2, Reliability: item 2 (per-root registries), item 5 (heartbeat and lifecycle reconciliation), item 3 (log configuration), item 11 (stall visibility).
- Phase 3, Integration: item 4 (merge/integration flow), item 7 (dispatch attempt records).
- Phase 4, Scale: item 8 (cross-computer groups).
- Phase 5, Cleanup: item 10 (docs and counts), item 12 (`pendingNudge`).

The order is a recommendation. Items 1, 6 and 9 are the ones that most change the safety of the system.

## Verification plan

Per item, the test to add or run:

1. Verdict auth: add a targeted test that proves a worker cannot authorize its own verdict. A session bound to a task calls `board_verdict` and must be rejected. This test must pass, or fail for the right reason, before any fix is applied.
2. Per-root registries: start two board roots in one process and assert both serve requests. Currently the second silently no-ops.
3. Log configuration: set a custom log dir and assert logs are written there and rotate.
4. Integration flow: apply a shadow worktree through the new tool and assert the target branch contains the change.
5. Heartbeat: simulate a worker that finishes an envelope without `session.idle` and assert the task leaves `running`.
6. DAG correctness: create a dependency cycle and assert it is rejected; attach an edge type and assert `doneDeps` honors it.
7. Dispatch records: dispatch twice and assert two records with distinct ids and outcomes.
8. Cross-computer groups: run two store instances against a shared backend and assert both see the same board state.
9. Lock lease: hold the lock past the stale window with a live owner and assert it is not stolen.
10. Docs and counts: run the suite, record one count, and assert the docs quote it. Not verified until the suite runs.
11. Stall visibility: force a stall and assert the digest reports the flag.
12. `pendingNudge`: assert it either returns real nudges or is removed.

Items that depend on running the suite are "Not verified" in this lane.

## Documentation drift

- `TOOLS.md` claims `board_verdict` is main/root-only. The code allows any session bound to a task, `store.js:224`, `tools/tasks.js:435-442`.
- `GATES.md` describes a wake-text memory map. `review-gate.js` derives the gate from task state instead.
- Test counts disagree across sources: baseline 86, brief 99, MERGE-REPORT and parity report 108. One source of truth is needed; this is item 10.

These are documentation defects, not new runtime findings, and they should be fixed together with the code changes they describe.
