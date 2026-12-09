---
name: conjecture-swarm-dispatch
description: Use when dispatching a multi-agent swarm to solve conjectures in this repo - board tasks, one result package per lane, git worktrees, planner-worker-reviewer loop.
---
# Conjecture Swarm Dispatch

## When to use
Dispatching agents to attack one or more conjectures in C:\\Users\\Administrator\\Documents\\Repositories\\math.

## Unit of work
One conjecture = one lane = one results/<slug>/ package. Slugs are disjoint, so N conjectures run as N parallel workers with zero file collisions.

## Lane scoping
- files_touched is exactly ['results/<slug>/**'].
- Never let a lane touch CATALOGUE.md or site/; they are generated centrally.
- Each lane runs in its own git worktree identified by the board header [<task-id>;<worktree-id>].

## Novelty gate
Before dispatch and again before RESULT, check the exact target against current literature: the primary source page for the statement and the arXiv listing for the exact problem. Record the fetch date and the sources checked in SOURCES.md. Reject already-explored partials and incremental restatements.

The package records `NOVELTY: metric=<exact quantity> | published=<best published value + citation> | package=<this package's value> | beyond=strict|equal`; beyond=equal only for a counterexample to a claimed bound or an exact determination that closes the statement. A reproduction of a published result is not an end state: if the literature already contains the result, either sharpen the statement (a stronger version, a new quantity, a new family) or record the precise frontier that goes beyond it.

## Three-role loop
1. Planner (read-only): pin the statement, run the novelty check (exact target, primary source page plus arXiv listing, fetch date), bound the prior art, propose the attack. Posts RESULT.
2. Worker: write PROOF.md or COUNTEREXAMPLE.md plus verify.py; run it; commit verify-output.json. Any PROOF.md submission carries a Lean 4 artifact under lean/ with no sorry and a passing lake build, or lean_status partial with the formalized core and the remaining gap named; a written proof without either is a draft, not a submission. Posts RESULT.
3. Reviewer (read-only, cold: a distinct task and distinct session): independent math audit + reproduce verify.py output; checks the Lean gate (no-sorry Lean 4 artifact with passing lake build, or lean_status partial naming the formalized core and the gap); writes the exact line `APPROVED` (uppercase, trimmed) plus `reviewer_session`/`reviewer_task` and `NOVELTY-CHECK: published=<v> package=<v> result=pass|fail` in REVIEW.md. Posts RESULT.

## Convergence
Reviewer findings go back to the same worker via board_task_resume. Repeat rework -> re-verify -> re-review until verify.py passes and the reviewer approves. The L1 keeps dispatching rework and new attack angles while an end state is reachable. A lane does not stop at 'no witness found'. It ends only in one of: a finalized proof (gate green, cold review APPROVED), an exact determination (exhaustive certificate), or a precise frontier with the measured numbers and the exact reason it cannot continue. A finalized proof must be novel against the recorded literature check, not a restatement.

## Dispatch rules (learned)
- Every subagent call carries the task header on the first line: [<task-id>;<worktree-id>].
- Keep each task SMALL (one testable deliverable). A subagent turn is short; giant multi-deliverable briefs idle without finishing.
- A finished subagent flips its task to "review" and BLOCKS execute/subagent until a board_verdict/resume/cancel lands. Never bundle critical writes with optional ones in one execute call.
- Verify envelopes with read_shell (catches omissions) before board_verdict done.

## Slot policy
Topology is adaptive: fill the stack to the maximum the machine and provider allow. Start one L1 with 2-3 workers; add workers only when running lanes have posted STATUS and the new lane's files are disjoint; grow only while every running lane is green, and hold or shrink on rate-limit (429), RAM pressure, or stalled throughput. Capacity is adaptive; never pre-commit to a fixed worker count or session total.

## After the lane
Merge path: independent review → push branch → one PR per result to master → merge. Regenerate catalogue and site once at merge: python scripts/build_catalogue.py.
