---
name: conjecture-seven-phase
description: Use when solving or auditing a named mathematical conjecture - pin statement, prior-art bound, proof/counterexample, exact verify.py, independent review, publish.
---
# Seven-Phase Conjecture Resolution

## When to use
Any attempt to prove, disprove, or partially resolve a named conjecture, and any audit of an existing result package.

## Phases (in order)
1. **Pin the statement.** Copy the exact conjecture verbatim; record primary source, version/edition, exact location, quantifiers and domain in results/<slug>/STATEMENT.md. No paraphrase drift.
2. **Bounded prior-art search.** Declare the search scope (databases, indexes, date). Check the exact target against current literature: the primary source page for the statement and the arXiv listing for the exact problem. Record the fetch date and the sources checked in SOURCES.md. Reject already-explored partials and incremental restatements. A reproduction of a published result is not an end state: if the literature already contains the result, either sharpen the statement (a stronger version, a new quantity, a new family) or record the precise frontier that goes beyond it. An honest bound is required; an unbounded search is not.
3. **Attempt proof or counterexample.** Outcome is proved, disproved, partial, or documented open. Write PROOF.md or COUNTEREXAMPLE.md. Any PROOF.md submission carries a Lean 4 artifact under lean/ with no sorry and a passing lake build, or lean_status partial with the formalized core and the remaining gap named. A written proof without either is a draft, not a submission. PROOF.md records `NOVELTY: metric=<exact quantity> | published=<best published value + citation> | package=<this package's value> | beyond=strict|equal`; beyond=equal only for a counterexample to a claimed bound or an exact determination that closes the statement.
4. **Exact reproducible verification.** verify.py must use integer/rational exact arithmetic from the Python stdlib (fractions, int). No float comparisons. Exit 0 only if every check passes. Commit verify-output.json.
5. **Independent review.** A cold reviewer, a distinct task and distinct session, audits the math and reproduces the output. Write the exact line `APPROVED` (uppercase, trimmed) plus `reviewer_session`/`reviewer_task` in REVIEW.md.
6. **Publish.** meta.json status honest and matching evidence; push the branch, open one PR per result, merge after review, regenerate catalogue centrally.
7. **Reconcile.** Run scripts/verify_all.py and scripts/build_catalogue.py --check; statuses agree. Re-check the exact target against current literature before RESULT and record the fetch date.

## Eligibility gate (before phase 1)
Only genuinely open named conjectures. Check primary sources, subsequent papers, Mathlib, both repo branches, issues/PRs, and docs/prior-art-venues.md. No already-resolved targets, no formalizing prior external resolutions, no duplicate packages.

## Target selection
Prioritize established, significant open problems. A real advance beats a new catalogue row. Label partial results precisely.

## Completion rule
A package is complete only when verify.py passes with recorded output AND a reviewer has signed off. Prose alone is not a result. A lane does not stop at 'no witness found'. It ends only in one of: a finalized proof (gate green, cold review APPROVED), an exact determination (exhaustive certificate), or a precise frontier with the measured numbers and the exact reason it cannot continue. A finalized proof must be novel against the recorded literature check, not a restatement. Keep dispatching rework and new attack angles while any of those is reachable.
