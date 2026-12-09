# Harness v2

Harness v2 moves the research loop out of the model and into a state machine: a
Python sidecar owns durable state, thin plugins own agent-boundary policy, the
board is the transport, and the OpenCode server is the only agent runtime. This
document consolidates the four approved design specs (D1 cycle/state model,
D2 unified orchestrator, D3 Lean gate, D4 cutover and per-problem workspace) as
recorded on board session `ses_db5b426dbffeVkudPSFXaR2smX`. It describes the
design; no behaviour changes.

The sidecar package lives in `orchestrator/` (Python, standard library only).
Paths below are relative to the harness root unless stated otherwise; the math
repository is referred to as `math/`.

## 1. Four-layer architecture

```
OpenCode server: sessions, prompts, events, durable log
 ▲ HTTP/SDK (only channel)        plugin hooks ▼
plugins/orchestrator (thin tools) + plugins/board (transport, admission, briefs)
 ▲ boardctl CLI / board files      Python sidecar ▼ (never calls an LLM)
orchestrator daemon: plan→dispatch→wait→review→gate→land→retro
 └ Lean/gate subprocesses + verify runs in a Job Object
```

- **OpenCode server.** External service. It provides sessions, prompts, events
  and a durable session log; `prompt` returns when the message is queued, not
  when the round is done. The sidecar probes and reconnects with backoff; it
  never owns, restarts or kills the server.
- **Thin plugins.** `plugins/orchestrator` (operator surface) and
  `plugins/board` (transport, admission, briefs). They own agent-boundary policy
  only: admission, context injection, tool surface, briefs. No loop logic and no
  timers that mutate research state.
- **Board transport.** The file-backed board protocol (`plugins/board/src/store.js`:
  directory lock with 20 ms retry and 10 s stale takeover, atomic rename;
  `bind.json` maps sessions to tasks). It carries tasks, briefs, STATUS/ASK/
  RESULT/HOLD/VETO messages, verdicts, resume/cancel and wake notices. It does
  not carry full proofs, notebook records or verifier reports: RESULT carries
  ids and an envelope, the notebook carries the content.
- **Python sidecar.** `orchestrator/`. Owns all durable logic: loop state,
  semantic waiting, lanes, the verify gate, completion revalidation, retries and
  status. It never calls an LLM. The OpenCode SDK/HTTP is the sole channel to
  agents: no shared memory, no plugin calls from Python.

Implemented today in `orchestrator/`: `daemon.py` (HTTP on 127.0.0.1 with a
bearer token; `GET /health`, `GET /status`, `POST /stop`), `supervisor.py`
(start/stop/status/reconcile), `windows.py` (mutex, process identity, job
objects, tree termination), `state.py` (atomic status and journal under an
msvcrt byte-range lock), `opencode.py` (session client with exponential backoff
and idempotency keys), `notebook.py` (per-problem notebook). Planned by the D2
MVP split: `board.py`, `round.py`, `verify.py`, `plugins/board/bin/boardctl.js`
and `plugins/orchestrator/index.js` (migration M3/M4/M5 below).

State layout: `state/orchestrator/<board_hash>.{lock,json,journal.jsonl,control}`,
`runs/<run_id>/`, `logs/`. `<board_hash>` is the first 12 hex of sha256 over the
normcase absolute board root. The status JSON is a hint; the board, the journal
and the session log are authoritative.

**Windows process model.** The sidecar runs detached
(`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`), single instance via the named
mutex `Local\opencode-orchestrator-<board_hash>`. Stop is `POST /stop` plus the
control file `stop`, then `taskkill /PID /T /F` after a 30 s grace. Process
identity is `(pid, creation_time)`, so a reused pid is never killed. Workers are
sessions: stopping one means interrupt and wait, never `taskkill` on the server.
Lean and verify children run in a Job Object (`KILL_ON_JOB_CLOSE`,
`TerminateJobObject` on timeout). There is no flock, `/proc`, `killpg` or
`setsid`.

**Recovery.** Board, journal and session log are authoritative; events are
hints. On restart the sidecar reconciles: idle with a RESULT goes to review,
active sessions are reattached, gone ones are redispatched. Two stalls move the
round to blocked with the exact failing command; a red gate means rework, up to
the maximum attempts.

## 2. Notebook and round model

### Store and ownership

The canonical notebook is a file-backed store outside worktrees at
`<board_dir>/notebooks/<slug>/`, beside the board's durable state (board dir
default `C:/Users/Administrator/.local/share/opencode/board`). Every task has its
own worktree, so a package-local notebook would diverge across the conductor,
worker and verifier worktrees of one lane. At lane completion the conductor
exports a committed snapshot to `results/<slug>/NOTEBOOK.md` and
`results/<slug>/knowledge/`.

Layout, implemented in `orchestrator/notebook.py`:

```
.lock                        per-slug lock (pid, host, created, token; stale takeover)
requests.json                request_id -> stored result, for idempotent replay
records/<record_id>.json     overview/route/conjecture/experience/lead/feedback/report
facts/<fact_id>.json         content-addressed facts, verified or revoked
knowledge/proofs/<fact_id>.md
```

### Records

Record types and display prefixes: overview `O`, route `R`, conjecture `C`,
experience `E`, lead `L`, feedback `V`, report `P`. Display ids are assigned
under the write lock in creation order and stay stable through edits and
revocation. Every record carries a revision; an update must name the revision it
expects, and a mismatch is a conflict to reread, not a retry. `request_id` is a
creation-only idempotency key: a replay returns the first result unchanged, and
a changed payload under the same key conflicts. Feedback is service-written
only (`author: service`).

Kind-specific statuses: overview `current` (exactly one live per slug); route
`proposed | planned | active | parked | failed | completed`; conjecture
`open | proved | refuted | reopened` (ordinary updates only `open`/`reopened`;
the service sets `resolution_fact_id` on proved); experience
`open | archived` with a required subtype `method | boundary | review`; lead
`open | archived`; feedback `recorded`; report `recorded | archived`.

### Facts

A fact is content-addressed: `fact_id` is the first 16 hex of sha256 over the
sorted-key JSON of `[problem_id, sorted predecessors, sorted glossary pairs,
whitespace-collapsed statement, whitespace-collapsed proof]` in UTF-8. Formatting,
line endings and predecessor order never change the id. A fact enters the store
only through publish, which validates the whole predecessor closure under the
per-slug lock: every predecessor must exist, be verified and be acyclic.

A usable premise is a fact that is still `verified` at read time; a revoked
ancestor makes every descendant unusable.

### Roles

Three agents under `agents/`:

- **conductor** (new): owns the lane. May write the overview, official route
  statuses, conjecture creation and assignment, and its own reports (including
  the four-hour audit). May request fact review. May not submit facts, write
  feedback, publish, or edit another author's record.
- **worker** (edited): one conjecture per round. May write its own conjecture
  proposals, classified experience, leads, reports and fact submissions. May not
  edit the overview or official route statuses, archive others' reports, write
  feedback, or publish.
- **verifier** (new): one independent session per submission or review. May
  write only its verification report and up to three predecessor fact-review
  proposals. May not write facts, notes, feedback, conjecture states or
  publications.

The notebook service validates the role from the bound task record and applies
publication and revocation under the write lock. No agent publishes.

### Round cycle

```
conductor opens/updates a route
  -> creates a conjecture (complete body, premises)
  -> assigns it on a worker board task
  -> worker round: draft, report or fact_submit
  -> conductor dispatches a cold verifier task per pending submission
  -> service adjudicates and writes feedback
  -> conductor reads feedback: reassign (rework), follow-up conjectures,
     route repair, or propose completion
```

A conjecture leaves the cycle only as proved or refuted (with an independent
certificate) or as a recorded precise frontier. The lane leaves only at a
finalized proof, an exact determination, or a precise frontier with measured
numbers and the exact reason it cannot continue.

### Round state machine

Per role-round, persisted in `<store>/progress.json` (atomic temp-file plus
replace):

States: `created, running, waiting, retrying, review, rework, done, blocked,
stopped, deadline, max_rounds, cancelled`.

Transitions:

- `created -> running`: the conductor dispatches the task.
- `running -> waiting`: round exit code 0.
- `running -> retrying`: exit code not 0/124; `consecutive_failures += 1`.
- `running -> retrying`: exit code 124 (hard timeout); the failure counter resets.
- `waiting -> running`: wake returns a nonempty changed list.
- `waiting -> stopped`: stop file or `stop-request.json`.
- `running|waiting -> deadline`: the project deadline passed.
- `running|waiting -> max_rounds`: the configured round limit was reached.
- `retrying -> running`: after `retry_interval`.
- `retrying -> blocked`: `consecutive_failures >= max_fail`.
- `running -> review`: the worker submitted a candidate; board task status review.
- `review -> done`: the service published the fact and the package gate is green.
- `review -> rework`: verifier rejection or feedback requires repair;
  `rework -> running` via `board_task_resume`.
- `any -> cancelled`: the conductor cancels.

Board mapping: `ready=created`; `running=running|waiting|retrying|rework`;
`review=review`; `done=done`; `failed=blocked`.

Configuration defaults (copied from the reference loop): `retry_interval` 5 s,
`hard_timeout` 14400 s, `max_rounds` 0 (off), `max_consecutive_failures` 5,
poll 3 s.

### Semantic wake fingerprint

For worker and verifier sessions (the conductor is interval- and event-driven):

```
parts = (('task',     sha256(normalized brief text)),
         ('overview', sha256(sorted overview entry digests)),
         ('routes',   sha256(sorted official-route entry digests)),
         ('facts',    sha256(sorted fact semantic digests)),
         ('feedback', sha256(sorted feedback entry digests)))
```

An entry digest hashes the semantic projection of the entry (id, title, body,
status, links, attributes and the details attachment body); a fact digest hashes
`{fact_id, statement, status, sorted predecessors, glossary_introduces,
external_refs, revocation, supersession}`. Proposed routes from non-conductor
authors are excluded. Reports, experience and leads are not wake inputs.

Volatile keys are stripped before hashing: `run_id`, timestamps (`created_at`,
`updated_at`, `revoked_at`, `superseded_at`, `checked_at`, `started_at`,
`finished_at`, `retry_after`), `revision`, `display_id`, `request_id`,
`record_request`, `report_path`, `research_policy_version`, `feedback_id`,
`feedback_error`, `deduplicated`, `requested_by`, `expected_revision`,
`expected_revisions`, `raw_verification`.

Read consistency: stat before and after; a changed input raises and is never
treated as an empty baseline. The conductor refuses to dispatch when nothing
changed, with the exact message:

```
[notebook] WAIT: no semantic change since round N (digest <8 hex>). Nothing dispatched.
```

When a round wakes, its brief appends `Host wake reason: <parts>. Read changed
inputs and resume persisted work.` and the model must not poll for assignments or
repeat an unchanged report.

### Publication and revocation

Submission: `notebook_fact_submit({statement, proof, predecessors[],
glossary_introduces?, intuition?, external_refs[], title?, source? {id,
revision}})`. The service computes the content id, rejects duplicate
predecessors, and requires the source conjecture to be `open` or `reopened` with
a matching revision and statement equality after whitespace collapse. It stores
the pending submission and proof attachment and returns
`{submission_id, accepted:false, published:false, stage:'queued'}`; verification
is asynchronous so no session blocks another.

Independent review: a cold verifier reads the statement, proof, predecessor
statements, definitions and proof paths, and returns
`{verification_report: {summary, critical_errors[], gaps[]}, verdict,
repair_hints}`. Acceptance requires the correct verdict, empty
`critical_errors`, empty `gaps` and empty `repair_hints`.

Adjudication: `notebook_review_submit(report)`. The service validates the report
shape, then under the write lock rechecks active predecessors, source revision
and glossary conflicts, writes the proof, publishes the fact, sets the
conjecture to proved with `resolution_fact_id` atomically, and writes feedback.
Receipt fields include `accepted, published, fact_id, deduplicated,
write_error, feedback_error, durability_warning`. A correct verdict without
publication is not success.

Revocation: `notebook_fact_review({fact_id, action: 'revoke'|'supersede',
reason, expected_revision, replacement_id?, evidence_fact_ids?})` starts a fresh
independent verifier run. On `accepted=true` and `applied=true`, revoke marks the
target and all valid dependents revoked, increments revisions, keeps proofs in
history, sets `invalidated_by` on entries that referenced them, and reopens the
conjectures they resolved; the conductor then reassesses routes. Re-running a
revoke is harmless.

Supersession: the replacement must already be independently published, cover
every old hypothesis and range, and introduce no cycle. The old fact stays
verified and gains `superseded_by`; search prefers the replacement. A revoked
fact is never silently revived by republishing identical content.

Completion revalidation: the conductor proposes completion with the target
facts and final argument; a fresh verifier rechecks the full transitive proof
closure (historical acceptance is not enough) and the bridge to the original
statement. In the package, PROOF.md must derive STATEMENT.md from cited active
facts, and the package gate plus the Lean gate remain mandatory before
`board_verdict done`. LLM fact verification is not a formal certificate; Lean is
the separate hard gate.

## 3. Mandatory Lean gate

Every PROOF.md submission carries a Lean 4 artifact under `lean/` with no
`sorry` and a passing `lake build`, or `meta.lean_status` = `partial` naming the
formalized core and the exact remaining gap. A written proof without either is
a draft, not a submission.

- Root `lean/lakefile.lean` declares at least one `lean_lib`
  (`@[default_target] lean_lib MathConjectures where globs :=
  #[.andSubmodules \`MathConjectures]`). `lean/lean-toolchain` is pinned
  (v4.14.0) and every package must match it. Work is Mathlib-free: the offline
  toolchain has no Mathlib cache. A calibration stub
  `lean/MathConjectures.lean` imports `lean/MathConjectures/Theorem.lean`.
- Per-result Lean lives at `results/<slug>/lean/` (a lane's scope is
  `results/<slug>/**`). `templates/lean/` is provided but not auto-copied.
- `math/scripts/check_lean.py --slug <slug>` targets the root `lean/` plus every
  `results/*/lean/`. Per target it requires: a lakefile with at least one
  `lean_lib`; a toolchain equal to the root pin; no `require mathlib` and no
  `import Mathlib`; no `sorry`/`admit` after comment stripping; `lake build`
  (900 s timeout); and one `.olean` per source module, which closes the hole
  where a module is not in any target and never compiles. Exit 0 pass/skip,
  1 fail, 2 usage.
- The PROOF.md/COUNTEREXAMPLE.md Lean block is:
  `LEAN-STATUS: <meta value>`, `LEAN-TARGET: <lib>`,
  `LEAN-ARTIFACT: results/<slug>/lean/<path>`, `LEAN-GAP: <exact missing
  statement>` (partial only). `math/scripts/check_contract.py` rejects a missing
  block for `verified|partial`, meta disagreement, a missing artifact, an empty
  or TODO gap, and proved with `lean_status: none`. Counterexamples keep
  `verify.py` as the gate; claimed Lean formalizes the explicit witness.
- `.conjecture/gate.json` gains `{"name":"lean","run":"python
  scripts/check_lean.py --slug {slug}"}`; CI installs elan before running it;
  audit/land hosts need lake. A red gate means land exit 3.
- Worker and reviewer run, inside `results/<slug>/lean`: `lake build`, then
  `python scripts/check_lean.py --slug <slug>`, then `python scripts/gate.py
  <slug>`. The envelope reports target, sources, `sorry=0`, build exit, and
  `LEAN-GAP` for partial. The reviewer re-runs and checks statement fidelity.
- Add `results/*/lean/.lake/` to `.gitignore`.

This lane is harness engineering, not a conjecture lane: the NOVELTY and Lean
artifact gates do not apply to this document itself.

## 4. Per-problem workspace decision

- Worktrees become per problem instead of per task: `board_task_create` gains a
  `worktree_key` (the slug) and a `role`. Two tasks with one key share one path;
  removal is refused while a sibling task is live; the old
  `[task;wt-task]` header still admits.
- One `results/<slug>/**` glob per live writer stays enforced.
- Detached-HEAD risk: the host `worktrees.create` passes only `from` today, so
  commits on a detached HEAD are lost on removal unless a branch is passed.
  Keep the `problem/<slug>` branch until the PR merges.
- `math/scripts/land.py` remains the only integration path (cherry-pick the
  lane result onto `research` in a throwaway worktree, then audit, gate and
  evidence allowlist). Merging the lane branch to root duplicates land.py and
  bypasses its audit and gate.
- The evidence allowlist is closed (`land.py:313-322`): `NOTEBOOK.md` and
  `knowledge/**` must ride the gate content commit, not the evidence commit.
- The notebook store lives in the board directory, not in a worktree:
  `.conjecture/` is tracked and a run may write only `results/`.
- Role is metadata in `plugins/board/src/tasks/rules.js`, not a title
  convention.

## 5. Migration graph (M1-M5)

```
M1 -> {M2, M3} -> M4 -> M5
```

**M1 Freeze/drain.** Cancel automations `aut_2592bb4bd001bO5kB32BOrFu15` and
`aut_25386b142001UV2ALKwiVut8Y4`, freeze `deploy.md`, resolve running/review
rows, export board evidence.
Acceptance: automation fields gone, `board_digest` shows 0 running/review,
`git status` clean.

**M2 Board workspace.** `plugins/board/src/{ids,tasks/index,tasks/rules,
worktrees,admission/index,tools/tasks,tools/worktrees}.js` plus tests.
Acceptance: `node --test plugins/board/test/*.test.js` green; two tasks with one
key share a path; removal refused while a sibling is live; the old header
admits.

**M3 Sidecar core.** `orchestrator/{daemon,supervisor,windows,state,opencode}.py`.
Acceptance: a second start exits 3; the daemon survives its parent; `/health`
and `/stop` work; a fake server covers create/prompt/wait/interrupt/log.
Status: implemented in this package; the suite covers exactly these checks.

**M4 Round/verify/notebook/Lean.** `orchestrator/{board,round,verify,notebook}.py`,
`plugins/board/bin/boardctl.js`, Lean tests.
Acceptance: stub dispatch -> RESULT -> review -> gate -> verdict -> land; done
requires gate ok plus a distinct APPROVED; notebook `request_id` /
`expected_revision` idempotency; PROOF.md Lean block.
Status: `notebook.py` is implemented and tested; `board.py`, `round.py` and
`verify.py` are planned.

**M5 Operator surface, flip and E2E.** `plugins/orchestrator/index.js`,
`orchestrator/__main__.py`, `docs/harness.md`.
Acceptance: no auto-start; E2E with two slugs in parallel (one worktree per
slug, `land.py` exit 0, removal once, branch retained, catalogue `--check`
green); a rollback rehearsal restores the plugin snapshot and the automations.

## 6. Rollback

At M1/M5: `POST /stop` (the control file is the fallback), then
`taskkill /PID <pid> /T /F` after the 30 s grace. Restore the `plugins/board`
snapshot. Recreate the automations from their saved payloads. Keep the
worktrees, branches and `state/orchestrator`: new fields are ignored by old
code.

## 7. What is retired

- The loop tick in `skills/conjecture-loop-conductor/SKILL.md` as the
  orchestrator. Its plan/dispatch/review/land sequence is replaced by the
  conductor round cycle in a new `skills/conjecture-research-cycle/SKILL.md`.
  Keep the hard rules and the verification commands.
- The one-shot three-role loop in `skills/conjecture-swarm-dispatch/SKILL.md`.
  Keep the dispatch rules and the merge path.
- The `conjecture-seven-phase` driver phases as the lifecycle. Keep statement
  pinning and prior-art bounding as the conductor's opening beat.
- The `work` one-shot semantics of `math/scripts/conductor.py`: it now opens or
  continues a lane's round cycle instead of a single worker dispatch.
  `plan/claim/done/record-land` remain for admission and landing.
- Per-lane conductor state in `math/state/loop.json`. Lane research state moves
  to the notebook `progress.json`; conductor state keeps only `landed` and
  `lessons`.
- Kept unchanged: `math/scripts/gate.py`, `math/scripts/audit.py`, the Lean
  gate, the result contract, the board review/status gates,
  `math/scripts/land.py`, the novelty gate, and `plugins/proof-harness`.
