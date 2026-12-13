---
name: conjecture-loop-conductor
description: Run the autonomous conjecture loop: plan, dispatch, gate, review, land, retro
---
# Conjecture Loop Conductor

## When to use
Running the autonomous conjecture loop in C:/Users/Administrator/Documents/Repositories/math: discover targets, dispatch one worker per target, gate, review, land.

## Loop tick
1. Run `python scripts/conductor.py plan --json` in the repo root.
2. Execute each action in order, one board task per action:
   - `discover`: dispatch a read-only researcher with targets/SCHEMA.md; it returns candidate rows (slug, statement, source, field, score, notes) in its RESULT, screening each target for novelty (exact-target check against the primary source page and the arXiv listing, fetch date recorded) and rejecting already-explored partials and incremental restatements. The conductor appends them with `python scripts/targets.py add`; the researcher never writes targets/backlog.jsonl.
   - `work`: claim the target (`python scripts/conductor.py claim --slug S`), create one board task with files_touched ["results/S/**"], dispatch a worker. Brief must forbid editing outside results/S/, require the novelty check (exact target, primary source page plus arXiv listing, fetch date), and carry the persistence exit states: a lane ends only at a finalized proof, an exact determination, or a precise frontier with measured numbers and the exact reason it cannot continue.
   - `review`: create a cold reviewer task in a distinct session over results/S/; it writes REVIEW.md with the exact line `APPROVED` (uppercase, trimmed) plus `reviewer_session`/`reviewer_task` and `NOVELTY-CHECK: published=<v> package=<v> result=pass|fail`, checks the Lean gate (no-sorry Lean 4 artifact with passing lake build, or lean_status partial naming the formalized core and the gap), and lists any defects.
   - `land`: run `python scripts/land.py S <commit>` only after the task verdict is done, then push the branch and open one PR per result; merge after the cold review. Record with `python scripts/conductor.py record-land --slug S --commit <new-sha>`.
   - `retro`: append one lesson to docs/lessons/<field>.md.
3. Never dispatch two workers on the same slug. Topology is adaptive: fill the stack to the maximum the machine and provider allow. Start one L1 with 2-3 workers and grow only while lanes are green and files_touched are disjoint; hold or shrink on rate-limit (429), RAM pressure, or stalled throughput. Never pre-commit to a fixed worker count or session total.

## Hard rules
- Done means results/S/.gate.json ok true plus REVIEW.md containing the exact line `APPROVED` from a distinct reviewer. No prose completion.
- Publishing is independent review → PR → merge. Stage on `research` with scripts/land.py; local `master` is only `ALLOW_MASTER=1 ... --promote --unpublished` staging, never publication.
- `verify.py` is stdlib exact arithmetic. No floats, no third-party deps.
- One conjecture per results/<slug>/; the package is the unit of work and merge.
- If a lane stalls, resume with a new angle; a lane ends only at a finalized proof, an exact determination, or a precise frontier with measured numbers and the exact reason it cannot continue. A finalized proof must be novel against the recorded literature check, not a restatement.
- A reproduction of a published result is not an end state: beyond=equal is acceptable only for a counterexample to a claimed bound or an exact determination that closes the statement. If the literature already contains the result, either sharpen the statement (a stronger version, a new quantity, a new family) or record the precise frontier that goes beyond it.

## Verification
`python scripts/gate.py S`, `python scripts/build_catalogue.py --check`, `python scripts/verify_all.py`, `python -m unittest discover -s tests`.
