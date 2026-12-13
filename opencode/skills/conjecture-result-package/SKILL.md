---
name: conjecture-result-package
description: Use when creating or editing a results/<slug>/ package - required files, meta.json schema, verify.py contract, catalogue status vocabulary.
---
# Result Package Contract

## When to use
Creating a new results/<slug>/ package or fixing a contract failure.

## Required files
- meta.json (schema below)
- README.md (landing page: claim, status, how to verify)
- STATEMENT.md (exact pinned conjecture)
- SOURCES.md (primary source + bounded prior-art scope)
- verify.py (exact arithmetic, exits 0 only on pass)
- PROOF.md or COUNTEREXAMPLE.md (PROOF.md records `NOVELTY: metric=<exact quantity> | published=<best published value + citation> | package=<this package's value> | beyond=strict|equal`; beyond=equal only for a counterexample to a claimed bound or an exact determination that closes the statement. A reproduction of a published result is not an end state: if the literature already contains the result, either sharpen the statement (a stronger version, a new quantity, a new family) or record the precise frontier that goes beyond it)
- REVIEW.md (strongly recommended; required for "done"; must contain the exact line `APPROVED` plus `reviewer_session`/`reviewer_task` and `NOVELTY-CHECK: published=<v> package=<v> result=pass|fail`)
- verify-output.json (committed output of verify.py)

## meta.json schema (exact keys only)
{
  "slug": "<dirname>",
  "title": "<one line>",
  "field": "combinatorics|number-theory|graph-theory|discrete-geometry|other",
  "statement_status": "proved|disproved|partial|open|withdrawn",
  "lean_status": "verified|partial|none",
  "date": "YYYY-MM-DD",
  "sources": ["<non-empty strings>"],
  "credit": "<attribution>"
}

## verify.py contract
- Standard library only; exact integer/rational arithmetic (fractions, int).
- No float comparisons.
- Prints each check; exits 0 only when all pass.
- Run from the package dir: python verify.py; commit verify-output.json.

## Checks
- python scripts/check_contract.py [slug]
- python scripts/verify_all.py
- python scripts/build_catalogue.py --check

## Status honesty
proved/disproved need a complete argument. partial is a real partial theorem. open documents an attempt. withdrawn is a mis-pinned or retired statement. Any PROOF.md submission carries a Lean 4 artifact under lean/ with no sorry and a passing lake build, or lean_status partial with the formalized core and the remaining gap named. A written proof without either is a draft, not a submission.
