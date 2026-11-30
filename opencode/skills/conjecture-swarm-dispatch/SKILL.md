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

## Three-role loop
1. Planner (read-only): pin the statement, bound the prior art, propose the attack. Posts RESULT.
2. Worker: write PROOF.md or COUNTEREXAMPLE.md plus verify.py; run it; commit verify-output.json. Posts RESULT.
3. Reviewer (read-only): independent math audit + reproduce verify.py output; signs REVIEW.md. Posts RESULT.

## Convergence
Reviewer findings go back to the same worker via board_task_resume. Repeat rework -> re-verify -> re-review until verify.py passes and the reviewer approves.

## Dispatch rules (learned)
- Every subagent call carries the task header on the first line: [<task-id>;<worktree-id>].
- Keep each task SMALL (one testable deliverable). A subagent turn is short; giant multi-deliverable briefs idle without finishing.
- A finished subagent flips its task to "review" and BLOCKS execute/subagent until a board_verdict/resume/cancel lands. Never bundle critical writes with optional ones in one execute call.
- Verify envelopes with read_shell (catches omissions) before board_verdict done.

## Slot policy
Start with at most 3 workers; add a 4th/5th only when running lanes have posted STATUS and the new lane's files are disjoint.

## After the lane
Merge path: package lands on research, then a focused PR to master. Regenerate catalogue and site once at merge: python scripts/build_catalogue.py.
