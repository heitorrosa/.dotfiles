---
name: conjecture-discovery
description: Screen and append open conjecture targets to the ledger without proving them
---
# Conjecture Discovery

## When to use
The conductor's plan emits `discover`, or the queue has no proposed/eligible target. Produce candidates for targets/backlog.jsonl, never proofs.

## Eligibility gate (all must hold)
1. Named, still-open conjecture with an exact statement and a primary source (paper, OEIS, survey).
2. Search results/ and targets/ first: no duplicate slug, no duplicate normalized statement, no already-resolved problem.
3. The statement is fully quantified and falsifiable or provable; no vague "improve bounds" without a target.
4. At least one plausible attack exists: finite search, construction, induction, extremal argument, or reduction.
5. Significance is stated in one sentence: what changes if it is settled.

## Screening score (0-100)
- 40 exactness and source quality
- 30 plausible attack in this repo's stdlib-verifiable style
- 20 significance
- 10 novelty versus the existing catalogue
Default 50 when unsure. Do not inflate.

## Append
`python scripts/targets.py add --slug <kebab-case> --statement "<exact statement>" --source "<url or citation>" --field <area> --score <n> --notes "<attack sketch>"`
Duplicate slug or normalized statement exits 2; that is the dedupe working, not a failure.

## Output
One row per candidate, then a short list: slug, statement, why open, attack sketch, what would count as proved vs partial. Never write into results/; discovery stops at the ledger.
