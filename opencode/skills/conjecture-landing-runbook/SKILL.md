---
name: conjecture-landing-runbook
description: Use when landing a finished results/<slug> package onto the research branch - rebase, re-gate, re-review, board export, land.py exits
---
# Conjecture Landing Runbook

## When to Use
A package has gate-green C and an approved R and must reach the research branch (PR #N research->master).

## Procedure
1. `git fetch origin`; H = origin/research head. One landing at a time (land.py lock; exit 4 = wait).
2. Tmp branch at H; cherry-pick the content commit C -> C'. `git diff C C' -- results/<slug>` must be empty.
3. Re-gate at C': `python scripts/gate.py <slug>` and `--json`. Exit 0, `.gate.json` records commit C'. Ensure `base_sha` is set (the commit the content was based on) or audit H6 fails.
4. Cold re-review at C' in a distinct session: the reviewer is read-only, so it reads the C' tree at the landing worktree path and posts the exact `REVIEW.md` text (`reviewed_head: <C'>`, `APPROVED`, `NOVELTY-CHECK`). The evidence worker commits it.
5. Board export: `python scripts/board_export.py --slug <slug>` then `--check` (exit 0). Commit BOARD.md and board.jsonl.
6. H1: exactly one live writer task may declare `results/<slug>/**`. Cancel stale rows in review first (board_task_list, then board_task_cancel).
7. Evidence R'' on C': only allowlisted evidence paths - REVIEW.md, force-added .gate.json, BOARD.md, board.jsonl, verify-output.json.
8. `python scripts/land.py <slug> <R''>`. Exits: 0 staged; 1 usage; 2 cherry-pick conflict (report paths, stop); 3 gate red (rework); 4 lock (wait ~10 min stale window); 5 promote preconditions (each unmet condition is listed - fix it); 6 commit touches paths outside the package (the research head moved or the branch is not the head - rebase again); 7 remote configured (push the branch and open a PR, or --unpublished).
9. On exit 0: `git push origin research`. The PR updates itself. Never push master.

## Pitfalls
- A direct-workspace session writes traces under its package glob into the canonical checkout and taints concurrent sessions ("unattributed changes"). Run landings sequentially and archive traces between them.
- `.gate.json` is ignored but re-included by `!results/*/.gate.json`: `git add -f`.
- A stale board export or a later board post invalidates H8; refresh it last.
- Windows CRLF breaks H9 checks on traces; set core.autocrlf=false for the worktree.
- land.py rewrites `.gate.json` with its own commit/base_sha at landing: the PR head's values differ from the package commit's.
- Never force push a PR branch; rebuild linearly instead.