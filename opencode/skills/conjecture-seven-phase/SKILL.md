---
name: conjecture-seven-phase
description: Use when solving or auditing a named mathematical conjecture - pin statement, prior-art bound, proof/counterexample, exact verify.py, independent review, publish.
---
# Seven-Phase Conjecture Resolution

## When to use
Any attempt to prove, disprove, or partially resolve a named conjecture, and any audit of an existing result package.

## Phases (in order)
1. **Pin the statement.** Copy the exact conjecture verbatim; record primary source, version/edition, exact location, quantifiers and domain in results/<slug>/STATEMENT.md. No paraphrase drift.
2. **Bounded prior-art search.** Declare the search scope (databases, indexes, date). Record scope and outcome in SOURCES.md. An honest bound is required; an unbounded search is not.
3. **Attempt proof or counterexample.** Outcome is proved, disproved, partial, or documented open. Write PROOF.md or COUNTEREXAMPLE.md.
4. **Exact reproducible verification.** verify.py must use integer/rational exact arithmetic from the Python stdlib (fractions, int). No float comparisons. Exit 0 only if every check passes. Commit verify-output.json.
5. **Independent review.** A reviewer distinct from the author audits the math and reproduces the output. Sign REVIEW.md.
6. **Publish.** meta.json status honest and matching evidence; regenerate catalogue centrally.
7. **Reconcile.** Run scripts/verify_all.py and scripts/build_catalogue.py --check; statuses agree.

## Eligibility gate (before phase 1)
Only genuinely open named conjectures. Check primary sources, subsequent papers, Mathlib, both repo branches, issues/PRs, and docs/prior-art-venues.md. No already-resolved targets, no formalizing prior external resolutions, no duplicate packages.

## Target selection
Prioritize established, significant open problems. A real advance beats a new catalogue row. Label partial results precisely.

## Completion rule
A package is complete only when verify.py passes with recorded output AND a reviewer has signed off. Prose alone is not a result.
