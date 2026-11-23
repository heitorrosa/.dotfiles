---
name: simple-commits
description: Use when committing - small one-concern granular commits
---
# Simple Commits

## When to Use
Use whenever you finish work and need to record it in git. This repo favors many small, auditable commits over one large one. Each commit is one concern, with a short plain lowercase imperative message. No conventional-commit prefixes.

## Core Rule: Granular, One Concern Per Commit
- Never commit a whole refactor or a whole directory tree in one commit. Split it into small chunks that could each be audited on their own.
- Keep tests/ separate from main/. Test changes get their own commit(s), never bundled with the code they test.
- Split main/ changes by concern too: config/deps, core modules, feature packages, callers/rewiring, removals each get their own commit.
- If you catch yourself staging files from unrelated directories or concerns, stop and split.

## Procedure Steps
1. `git status` - see exactly what changed; note pre-existing unrelated deletions, never stage them.
2. `git diff` - read the full change and identify the distinct concerns; map each file to exactly one concern.
3. Plan the commit set BEFORE staging: list each commit with its exact file paths. Keep tests/ out of main/ commits; split main/ by concern.
4. For each chunk: `git add <specific paths>` (never `git add -A`, `git add .`, or bare `git add -u`). Include deleted files by explicit path.
5. `git diff --cached --name-status` - confirm only this chunk is staged and no forbidden files appear.
6. `git commit -m "<short lowercase imperative message>"` - 4-9 words, no prefix, no trailing period.
7. Repeat steps 4-6 for every chunk.
8. Verify: `git log -N --oneline` (granular history, consistent style) and `git status --short` (nothing unintended left).

## Pitfalls
- Do NOT bundle a whole feature/refactor into one commit. This is the main failure mode.
- Do NOT mix tests/ with main/ in one commit.
- Do NOT use conventional-commit prefixes (`fix:`, `feat:`, `perf:`, `chore:`, `refactor:`) or scopes (`wallet:`). Recent history dropped them.
- Do NOT capitalize the message, add a trailing period, or use one-word non-imperative messages ("test", "review", "simplification").
- Do NOT stage the three pre-existing unrelated deletions: `DESIGN.md`, `PRODUCT.md`, `base-requirements.txt`.
- Do NOT use `git add -A`, `git add .`, or bare `git add -u`; always stage by explicit path.

## Verification Steps
- `git log -N --oneline` shows several small commits, each one concern, style consistent.
- `git show --stat HEAD` on a few commits shows each touched a narrow coherent file set (test commits touch only tests/, main commits touch one concern).
- `git status --short` shows the 3 pre-existing deletions as the only leftover changes.

## Observed style (reference examples)
- `7b95711 inline quarterly export prep in the scrape pipeline`
- `881067d single-source the jwt algorithm constant`
- `68de83f remove dead wallet auth singleton`
- `e92b128 split csrf out of security headers`
