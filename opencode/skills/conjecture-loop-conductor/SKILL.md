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
   - `discover`: dispatch a researcher with targets/SCHEMA.md; it appends candidates with `python scripts/targets.py add`.
   - `work`: claim the target (`python scripts/conductor.py claim --slug S`), create one board task with files_touched ["results/S/**"], dispatch a worker. Brief must forbid editing outside results/S/.
   - `review`: create a reviewer task over results/S/; it writes REVIEW.md with APPROVED or a defect list.
   - `land`: run `python scripts/land.py S <commit>` only after the task verdict is done. Record with `python scripts/conductor.py record-land --slug S --commit <new-sha>`.
   - `retro`: append one lesson to docs/lessons/<field>.md.
3. Never dispatch two workers on the same slug. Capacity: 3 lanes initially, 5 once every lane has ACKed and posted STATUS.

## Hard rules
- Done means results/S/.gate.json ok true plus REVIEW.md approved. No prose completion.
- Commits land on `research` via scripts/land.py (serialized lock). `master` only with APPROVED + green gate + ALLOW_MASTER=1.
- `verify.py` is stdlib exact arithmetic. No floats, no third-party deps.
- One conjecture per results/<slug>/; the package is the unit of work and merge.
- If a lane stalls twice, mark the target blocked with the exact failing command and move on.

## Verification
`python scripts/gate.py S`, `python scripts/build_catalogue.py --check`, `python scripts/verify_all.py`, `python -m unittest discover -s tests`.
