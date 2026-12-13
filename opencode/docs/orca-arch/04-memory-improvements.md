# Memory and Context-Injection Improvements

## Scope and sources

This document audits the memory and context-injection system of this checkout and ranks improvements by impact and effort. It is read-only: no source file was changed to produce it.

The findings come from one memory/context audit lane. Its source material is reproduced here with the same file paths and line numbers. Where a fact was not verified, this document says "Not verified" rather than guessing.

Primary sources read for the audit:

- memo SQLite schema and operations: C:/Users/Administrator/Documents/Repositories/memo/src/memo/schema.sql, operations.py, core.py, summary.py.
- memo plugin: plugins/opencode-memo/index.js, hooks.js.
- Skills: C:/Users/Administrator/.config/opencode/skills and C:/Users/Administrator/.config/opencode/.memo-sync.json (absent).
- Board: C:/Users/Administrator/.local/share/opencode/board/*.json, *.tasks.json, briefs/, *.metrics (plugins/board/README.md:79-94, docs/HOOKS.md:19,105).
- Sessions, tool output and channels: C:/Users/Administrator/.local/share/opencode/opencode.db, tool-output/, channels/.
- Instruction memory: agents/asuka.md sections 2, 13, 14; memo repo INSTRUCTIONS.md:1-11.
- Configuration: acp.jsonc, opencode.json.

## Memory map

Semantic memories, the skill index and SOUL are one memo SQLite DB behind MCP.

- soul_spec and soul_entries are defined at C:/Users/Administrator/Documents/Repositories/memo/src/memo/schema.sql:15-16.
- Caps are 20 entries and 2000 characters at operations.py:149-150, enforced at 212-215.
- soul_write is at core.py:123-126.

Skills: 11 local SKILL.md files under C:/Users/Administrator/.config/opencode/skills. The memo row is the durable copy. Sync state in .memo-sync.json beside the skills dir (hooks.js:133-142) is absent.

Board history: C:/Users/Administrator/.local/share/opencode/board/*.json, *.tasks.json, briefs/, *.metrics (plugins/board/README.md:79-94).

Sessions, tool output and channels: C:/Users/Administrator/.local/share/opencode/opencode.db, tool-output/, channels/.

Instruction memory: agents/asuka.md sections 2, 13, 14; memo repo INSTRUCTIONS.md:1-11.

## Injection map

Every render, the memo plugin appends hermes-block.md, then the frozen memo://summary and pending nudges (plugins/opencode-memo/index.js:78-88; hooks.js:260-289).

The summary is bootstrap_text: SOUL first, orientation, top 10 memories, full skill index, stats (memo src/memo/summary.py:46-67).

The skill index is native <available_skills>. Bodies load by native skill. skill_sync applies deltas at session start (hooks.js:225-241).

The board injects identity only (plugins/board/docs/HOOKS.md:19,105).

Compression: billion-context is enabled at 55%/20% (acp.jsonc:4-18). Native auto-compaction is off (opencode.json:47-49). The memo compaction hook supplies a summary (index.js:97-109).

## Gaps

1. Injection endpoint likely dead. Hooks default to http://localhost:8000/mcp with an empty token (hooks.js:12-13), but memo MCP is http://localhost:5000/mcp with a bearer (opencode.json:77-83). MEMO_ENDPOINT and MEMO_TOKEN are unset (verified with Test-Path).
2. No .memo-sync.json in ~/.config/opencode, so skill_sync never completed here.
3. README:18-23 claims frozen MEMORY.md/USER.md snapshots. index.js:53-55 calls onSessionStart({}) and transform without userMd, so neither is written or injected.
4. The summary is frozen per session (index.js:43-58): soul_write or memory_save is invisible until the next session.
5. The compaction hook replaces event.result with only memory text (index.js:97-109), discarding the conversation summary.
6. hermes-block.md:1-5 and FALLBACK_BLOCK (hooks.js:23-28) have no SOUL line. If memo is down, SOUL never reaches the model.
7. Correction drift: asuka.md:129 and :373 call a correction a feedback memory; :130 and :363 route behavior corrections to soul_write. INSTRUCTIONS.md:9 agrees with soul.
8. Stale path: asuka.md:484 says board data is in ~/.config/opencode/board. It is in ~/.local/share/opencode/board (board README:79-84).
9. Subagents get no memo contract. worker/planner/reviewer/researcher contain no memo or memory instruction; they depend on the brief (asuka.md:396).
10. Curator is manual (asuka.md:421-441), with no telemetry (:425) and no .archive dir. grill-me is a 6-line alias of grilling (grill-me/SKILL.md:2-4).
11. ~/.local/share/opencode/channels exists but no channels plugin is installed (plugins: board, gui, opencode-memo, read-shell, sessions, vision). Persisted, never read.
12. No transcript index (asuka.md:445); board history is unbounded.
13. ctx/INSTRUCTIONS.md does not exist. The only INSTRUCTIONS.md on disk is in the memo repo.

## Ranked improvements

Ranked by impact/effort. Size is XS, S, M or L. Impact is H, M or L.

| # | Impact/Size | Finding | Fix | References |
|---|---|---|---|---|
| 1 | H/S | Endpoint and token mismatch | Align hooks default or env with opencode.json | hooks.js:12-13, opencode.json |
| 2 | H/S | Compaction drops summary | Append the memory block, do not replace | index.js:97-109 |
| 3 | M/S | False MEMORY.md/USER.md claim | Persist both or delete the claim | index.js:53-55, README:18-23 |
| 4 | M/S | Soul missing when memo down | Add a soul line to the block and fallback | hermes-block.md, hooks.js:23-28 |
| 5 | M/S | Correction routing contradiction | One rule across sections 2, 13, 14 | asuka.md:129,363,373 |
| 6 | M/M | Frozen snapshot | Refresh on memo writes or a short TTL | index.js:43-58 |
| 7 | M/S | Subagent memory contract | One line in the brief templates | plugins/board/references/*, agents/worker.md |
| 8 | L/S | Stale board path | Correct the path | asuka.md:484 |
| 9 | L/S | Skill overlap | Merge grill-me into grilling, create .archive | skills/grill-me, skills/.archive |
| 10 | L/S | Dead channels store | Reinstall the plugin or archive the data | channels/, plugins |
| 11 | L/L | Transcript recall | Add session search or document the limit | sessions plugin, asuka.md:445 |
| 12 | L/S | Board backups/worktree archive | Retention script | .local/share/opencode/board.bak-*, worktree-archive |

## Proposed roadmap

This is a proposed order derived from the ranking above. It adds no new findings. Phases run correctness first, then freshness and contracts, then cleanup, then recall.

Phase 1, correctness. Fix the injection and summary bugs before anything else:

- Item 1: the dead endpoint means nothing else injected by memo can be trusted, so align hooks with opencode.json first.
- Item 2: the compaction hook must not discard the conversation summary.
- Item 4: add the SOUL line to the block and fallback so SOUL survives when memo is down.
- Item 5: unify the correction rule across asuka.md sections 2, 13 and 14.
- Item 3: either persist MEMORY.md/USER.md or remove the false claim.

Phase 2, freshness and contracts:

- Item 6: refresh the frozen snapshot on memo writes or after a short TTL.
- Item 7: give subagents one memo contract line in the brief templates.

Phase 3, cleanup:

- Item 8: correct the stale board path.
- Item 9: merge grill-me into grilling and create .archive.
- Item 10: reinstall the channels plugin or archive the data.
- Item 12: add a retention script for board backups and worktree archive.

Phase 4, recall:

- Item 11: add session search or document the transcript limit.

## Verification plan

Each item names the check that proves it. Checks are a unit test, a live log assertion, or a config diff.

| # | Check type | Proof |
|---|---|---|
| 1 | config diff | hooks base URL and token source match opencode.json:77-83; MEMO_ENDPOINT and MEMO_TOKEN resolve |
| 2 | unit test | compaction hook output contains both the conversation summary and the memory block |
| 3 | unit test | onSessionStart writes MEMORY.md and USER.md, or README:18-23 no longer claims them |
| 4 | unit test | render with memo unreachable still emits a SOUL line from FALLBACK_BLOCK |
| 5 | config diff | asuka.md:129,363,373 and INSTRUCTIONS.md:9 state one correction rule |
| 6 | live log assertion | a soul_write or memory_save is visible in the same session within the TTL |
| 7 | config diff | each brief template and agents/worker.md contains one memo contract line |
| 8 | config diff | asuka.md:484 points at ~/.local/share/opencode/board |
| 9 | config diff | skills/grill-me is merged into grilling and skills/.archive exists |
| 10 | config diff | channels plugin is installed or channels/ is archived |
| 11 | live log assertion | a session search returns a prior transcript, or asuka.md:445 documents the limit |
| 12 | config diff | a retention script exists and prunes board.bak-* and worktree-archive |

## Open unknowns

- Whether a memo server also listens on :8000. If it does, gap 1 is moot.
- Whether ctx/INSTRUCTIONS.md belongs to another checkout.
