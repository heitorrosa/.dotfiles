# Testing

The suite is dependency-free: it uses the Node built-in test runner
(`node:test` + `node:assert`) and never imports the plugin entry point. Each
test imports a single service module directly and injects fakes.

## Run

From the fork directory:

```powershell
cd C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split
node --test test/*.test.js
```

Baseline (measured with Node v26.13.1 on this fork):

```
tests 113
suites 0
pass 113
fail 0
cancelled 0
skipped 0
todo 0
duration_ms ~410
```

The board records lane minimums of 113 passing in the hooks and tools lanes; the
full run above is the authority. Re-measure after adding tests.

There is no `npm test` script by design; the command above is the contract. A
single file can be run the same way:

```powershell
node --test test/status-gate.test.js
```

There are no bare scripts to run beyond the test command. Helper fixtures live
inside each test file rather than a shared `test/support` module, so a fork can
take one test file without the rest.

## Test files

| File | Covers |
| --- | --- |
| `test/absolute-brief.test.js` | Brief path validation (absolute vs traversal). |
| `test/admission.test.js` | Header check, readiness, deps, max workers, dispatch. |
| `test/completed-result.test.js` | `RESULT` transition to `review`. |
| `test/config.test.js` | Defaults, file override, numeric coercion. |
| `test/equivalence.test.js` | Behavior parity with the pre-split modules. |
| `test/gate-order.test.js` | Review-before-status ordering and terminal bypass. |
| `test/hooks.test.js` | `registerHooks` ordering, refusal channel, fail-open, `{ registrations, abort }`. |
| `test/liveness-idle.test.js` | Idle detection and idle → review. |
| `test/nesting.test.js` | Nested/parent task handling. |
| `test/parity.test.js` | Pre-split vs post-split behavioral parity. |
| `test/review-gate.test.js` | Review debt arm/allowlist/clear. |
| `test/review-policy.test.js` | `normalizeReview`, `reviewWakeText`. |
| `test/review-wake.test.js` | Wake text → gate note. |
| `test/scheduler.test.js` | Promotion, pending nudge, escalation. |
| `test/session-history.test.js` | Board block identity stability. |
| `test/status-gate.test.js` | Cadence counters, block, reset, isolation. |
| `test/system-block.test.js` | Stable board block rendering. |
| `test/tools.test.js` | Permissions, brief persistence, rate limit, attach/ACK, wake. |

## Isolation rules

- **Temp state only.** Tests that touch the filesystem point
  `OPENCODE_BOARD_DIR` at a fresh temp directory (or pass an explicit
  `board_dir`) and clean up. They never write to the real board directory
  `C:\Users\Administrator\.local\share\opencode\board`.
- **No plugin import.** Tests import `src/<module>.js`, not `src/index.js`.
  Hook wiring is exercised by calling the gate/service methods directly.
- **Injected clock.** Services take a `now` function, so time-based tests do not
  sleep; the "nudge fires on the time threshold" tests advance the fake clock.
- **Injected IO.** `worktrees` and `ctx.session` are faked; no real git
  operations run in unit tests. Shadow branches are covered by their own
  deterministic path checks.
- **No live state writes.** If you add a test, assert it leaves the real board
  dir untouched. A test that imports `index.js` and lets it read the live
  directory is a bug.

## Fork vs live

- The **fork** is the working tree you are editing:
  `C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split`.
  Run tests here.
- The **live** install is
  `C:\Users\Administrator\.config\opencode\plugins\board`. Do not run the suite
  against it while a swarm is running; tests that set `OPENCODE_BOARD_DIR` are
  safe, but a stray default-path test would read live files.
- The live copy is not automatically updated from the fork. Copy explicitly
  after the fork is green and the docs/migration checklist passes.

## Adding a test

1. Put it in `test/<area>.test.js`, importing one module.
2. Set a temp `OPENCODE_BOARD_DIR` in `before`/`after` if it touches disk.
3. Pass a controllable `now` for anything time-based.
4. Keep it under the same `node --test` invocation; no package installs.
5. Re-run the full command and update the baseline count in this file if it
   changes.

## What is not covered

- Real `git worktree` creation/removal against a repository (faked in unit
  tests; verify manually after a change to `worktrees.js`).
- OpenCode host hook delivery itself (the six registrations are verified by
  reading `index.js` and the live behavior, not by unit tests).
- Cross-process lock contention under real load (the mutex is unit-shaped, but
  a crash-during-write is not simulated).
