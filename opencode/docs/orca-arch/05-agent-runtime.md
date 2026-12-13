# 05 Agent runtime and context injection

## Overview

Orca assembles an agent's runtime in a fixed order: launch settings resolve first,
then the PTY environment is built, then instructions are assembled, then each agent
receives its files and prompt, then MCP servers, hooks and compaction are layered on.
The source is a read-only deep read of stablyai/orca on GitHub plus the orca.dev docs,
and all paths below are `src/...` relative to the Orca repo root at `main`.

The pipeline has seven stages, covered in order below: launch settings resolution,
environment assembly, instruction assembly, per-agent delivery, MCP delivery, hooks,
and compaction. The per-agent context table follows the pipeline, and config knobs
and open questions close the document. Where the research material is silent, this
document says "Not verified" rather than guessing.

## Launch settings resolution

`src/shared/agent-launch/choices/agent-choice-layers.ts:80-118` merges the layers
`[remembered, defaults, action, explicit]` (the merge itself is at line 83), with later
layers winning.

The user's raw CLI args outrank a layer at index 1 when `argumentOwner==='launch'`, or
at index 2 when `launchPreferencesYieldToAgentArgs` is set; after that,
`yieldAgentChoicesToArgs` drops any model or option the args already set.
`permissionMode` is carried across layers separately, at lines 109-117.

`agent-launch-settings.ts:61-79` defines the stored profile: `agentDefaultArgs`,
`agentDefaultEnv`, `agentCmdOverrides`, `permissionMode`, `agentChoices` and
`agentPermission`. That profile is projected at `:111-172` through
`composeAgentLaunchProfile`.

`tui-agent-launch-defaults.ts:176-196` composes permission flags with user args, and
explicit user text wins. At `:234-261` the user's env wins over Orca's defaults, and
Orca's permission env is filtered out where the user set the same name.

## Environment assembly

`src/main/ipc/pty/host-env/assembly.ts:43` defines `buildPtyHostEnv`, which builds the
PTY environment. Hook variables are injected at `:122-129`, and the OpenCode startup
prompt is injected at `:332`.

## Instruction assembly

`src/main/bots/bot-session-instructions.ts:32-72` assembles the bot preamble from
SOUL, MEMORY, topic descriptions, MCP server descriptions and skills.
At `:8-18`, `StructuredAgentDefinition.instructionsEachStart` decides whether the
preamble is rebuilt on each start. `:74-112` adds tool lines, and `:114-159` builds the
"Tools & Rules" skills section.

Later memory changes are delivered by `bot-turn-context.ts:95-213`: SOUL, MEMORY and
topics are diffed at turn start, and receipts distinguish the bot's own writes from
external changes.

## Per-agent delivery

- ACP agents: `src/main/acp/launch/acp-instructions.ts:5-49` writes one native
  instruction file per agent and points it at Orca's earlier-run files;
  `acp-folder-context-file.ts:9-34` writes the folder-context file; skill roots are
  linked via `acp-skill-roots.ts`.
- Claude Code (structured):
  `src/main/claude/structured/launch/claude-structured-launch-resolution.ts:55-60`
  sets `systemPrompt: {type:'preset', preset:'claude_code'}` and
  `settingSources: ['user','project','local']`.
- Codex: `src/main/codex/codex-home-paths.ts:10-19` mirrors the global AGENTS.md into
  the managed runtime home; `CODEX_SYSTEM_RESOURCE_ENTRIES` links skills, hooks and
  plugins.
- OpenCode: `src/main/opencode/opencode-instructions-config-dir.ts` plus the startup
  prompt at `assembly.ts:332`.

Per-agent context table:

| Agent | Instructions | MCP | Hooks | Permission args/env |
|---|---|---|---|---|
| Claude Code | structured system-prompt preset + setting sources | native config | managed hooks (Pre/PostToolUse) | `--permission-mode auto` |
| Codex | mirrored AGENTS.md + managed home skill/hook/plugin roots | native config | managed hooks | `--approve-for-me` |
| OpenCode | Orca instruction config dir + startup prompt | native config | plugin hooks | per profile |
| Gemini | GEMINI.md via ACP writer | ACP mcpServers | BeforeTool/AfterTool | `--yolo` |
| Cursor | cursor opening rule + `.cursor/instructions/orca.md` | native config | preToolUse/beforeShellExecution | `--auto-review` |
| Copilot | `.github/instructions/orca.instructions.md` | native config | managed hooks | `--yolo` |
| Qwen | QWEN.md | ACP | managed hooks | `--approval-mode yolo` |
| Kimi | `.kimi-code/AGENTS.md` | ACP | managed hooks | `--auto` |
| ACP others (Antigravity, CodeBuddy, Cline, Goose, Hermes, Devin, DSH, Grok, Kiro, Mimo, Kilo) | same native instruction file via `acp-instructions.ts` | ACP | managed hooks | DSH env `DSH_PERMISSION_MODE=danger-full-access` |

## MCP delivery

`src/main/mcp-servers/session-mcp-launch.ts:84-161` reads the bot's own servers from
its home folder, and the host list only when the bot opted in (`hostMcpServers`),
filtered by agent and workspace key at `:112-128`.

`session-mcp-tools.ts` relays servers with saved headers through Orca's loopback front
so secrets never hit argv, env or config. The bot's server wins a name collision at
`:82-83`. The token is `BOT_TOOLS_TOKEN_ENV` for bots and `MCP_TOKEN_ENV` otherwise
(`:120-126`). Codex gets it only in command env (`:147-151`).
`ENV_REFERENCING_AGENTS` is claude/pi (`:220`), and loopback is added to both NO_PROXY
spellings (`:222-241`).

ACP receives them as `mcpServers` via `acp-mcp-server.ts:24-33`, with relative
commands resolved against PATH, cwd and home, and unfindable servers dropped
(`:44-77`).

## Hooks

`src/main/agent-hooks/installation/managed-agent-hook-registry.ts:57-81` lists the
per-agent installers: claude, openclaude, codex, gemini, qoder, qwen-code, codebuddy,
antigravity, amp, cursor, droid, command-code, grok, copilot, hermes, devin, kimi, muse,
zcode, dsh, jcode and kiro. Each writes the agent's native hook config, and
Orca-managed hooks win over user-configured ones.

The runtime endpoint is `hook-endpoint.ts:7-15`, which writes
`hook-endpoint.json`/`agent-hook-endpoint.json` with protocol, host, port and token.
Agents POST to `http://127.0.0.1:$ORCA_AGENT_HOOK_PORT/hook/<source>` with
`authorization: Bearer <token>` and an `x-orca-session` header (`hook-post.ts:24-33`);
`hook-server.ts:22-45` serves it on loopback only.

Env names: `ORCA_AGENT_HOOK_PORT`, `_SESSION_ID`, `_AGENT_ID`, `_SESSION_NAME`.
Event names are per-agent; README examples are Claude PreToolUse/PostToolUse, Gemini
BeforeTool/AfterTool, Cursor preToolUse/beforeShellExecution, and Kiro/Jcode pre_tool.

## Compaction

Orca does not compact external agents; the agent does. Orca journals the provider's
boundary instead.

For Claude, this is `compact_boundary` with `pre_tokens`/`post_tokens`
(`claude-journal-compactions.ts:16-39,41-68`), with failed auto-compaction held until
the turn outcome at `:106-122`.

For Codex, this is `thread/compacted` and `item/*` `contextCompaction` with before and
after sizes from usage reports (`codex-structured-journal-compactions.ts:14-20,31-35,106-118`).

The actual retention policy is provider-side.

## Config knobs

Global knobs: `defaultTuiAgent`, `disabledTuiAgents`, `agentCmdOverrides`,
`agentDefaultArgs`, `agentDefaultEnv`, `permissionMode`, `agentChoices.{defaults,userArgs}`
and `agentPermission.{default,overrides,userArgs}`.

Per bot: `SOUL.md`, `MEMORY.md`, `memory/topics`, `README.md`, `tools.json`, and
`skills/` in the bot home.

Per workspace: the MCP server list keyed by `workspaceId`.

Per session env: `BOT_TOOLS_TOKEN_ENV`, `MCP_TOKEN_ENV`, and the four
`ORCA_AGENT_HOOK_*` names.

## Open questions

- The exact TUI (non-ACP) delivery point of the bot preamble string, typed first
  prompt versus config file, was not traced.
- Whether Claude/Codex TUI (non-structured) launches receive any injected system
  prompt is not verified.
- MCP server instructions fields are not consumed by Orca anywhere found.
- The full per-agent hook event-name matrix is only partially documented.
- Compaction retention is entirely provider-side; Orca records sizes only.

Skipped: the native-chat renderer and UI paths. Risk: a few per-agent details, such
as hook event names and TUI prompt delivery, are inferred from adjacent code.

Source research task: t-mxevs60b-1490.
