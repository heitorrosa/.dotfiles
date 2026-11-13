# Swarm charter: board v2 reconstruction

Goal: implement the reconstruction plan at
`~/.config/opencode/research/swarm-reconstruction-plan.md` into
`~/.config/opencode/swarm-build/`, then install it.

Root board id: `swarm-build`
Coordination: `board_attach("swarm-build")`, ACK to ALL, RESULT to ALL.

## Why no worktrees here

`~/.config/opencode` is not a git repository, so `ctx.worktree.create` cannot
be used for this build. Lanes share the build directory. File ownership is
disjoint per lane. The worktree feature itself is tested with a temporary git
fixture, not by building this tree in worktrees.

## Lanes

- lane-core: ids, store, tasks, tools, plugin entry, core tests.
- lane-hooks: admission, liveness, metrics, digest, hook tests.
- lane-sessions: sessions plugin and tests.
- lane-shell: read-shell plugin, worker.md, asuka-router.md, shell tests.

## Rules

- Only write files in your own lane list. Never edit another lane's files.
- Do not install anything into `plugins/` yet. Build under `swarm-build/`.
- Do not modify the live `plugins/board` or live `agents/asuka.md`.
- ESM only. `type: module`. No new npm dependencies.
- Core modules must not import `@opencode/plugin`; only `index.js` does, so
  tests can import modules directly.
- Tests use `node:test` and `node:assert/strict`, run with
  `node --test test/*.test.js`.
- Every lane posts ACK on start and RESULT on completion to ALL.
- RESULT envelope: Status / Mutations / Edge-Cases / Deliverables, max 300
  words, plus exact test command and output summary.

## Stop rules

- If a contract is ambiguous, choose the simplest reading, note it in the
  envelope, and continue.
- Do not wait for another lane. Implement against `CONTRACTS.md`.
- If a test cannot pass because another lane's module is missing, write the
  test with an import guard and report it as a cross-lane dependency.
