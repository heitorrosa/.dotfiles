# Bots

## What a bot is

A bot is a named AI teammate with a purpose, memory, a folder and automations, living on one computer and running your own Claude Code, Codex or other agent. It is not a separate model: the agent under it is whatever CLI the bot is configured to launch.

Jobs arrive from many places: chat, Slack, Linear, GitHub or a schedule. When a job is code work, the bot does not edit in place. It dispatches a worker into its own worktree, so the bot stays a coordinator while the worker does the isolated change.

## Data model

There is one persisted Bot record per bot. Records are parsed by a zod schema that drops only unreadable records and tolerates malformed optional values with "catch(undefined)", so one bad field never voids the bot.

Each bot owns:

- a home folder,
- a hidden folder-workspace,
- at most one ongoing Home Chat.

Bot fields, abridged: id, name, hostId, folder, folderWorkspaceId, agent, avatar, avatarColor, avatarOutfit, paused, permissionMode, launch, notifications {needsPermission, taskComplete, couldNotFinish}, members[], slack, slackApps[], linear, linearWorkspaces[], github, discordServers[], slackMirror, google, googleAccounts[], hostMcpServers, skillProjects[], projectId, sidebarOrder, chatSessionId, lookAround, tidyUp, itemsStale, firstRun, remoteOfferKickoff, acceptedOffers[], handedPairedWorkspaces[], importedFrom, sharedFrom, createdAt, updatedAt.

Key files: src/shared/bot-types.ts (re-exports src/shared/bots/bot-record-schemas.ts; helpers normalizePersistedBots, botFolderName, botHasConnector); src/shared/bots/bot-record-schemas.ts.

BOT_AGENTS includes claude, codex, opencode, gemini, cursor, copilot, qwen-code and others. Limits include name 64 chars, 200 members, 8 connector workspaces, 7 Discord servers, 20 skill projects.

## Home folder layout

The home is an ordinary folder workspace filed under the hidden Bots project group. Inside it Orca keeps the bot's identity, memory and instructions:

- "bot.json": id, name, agent, avatar fields.
- "SOUL.md": identity.
- "MEMORY.md": long-term memory.
- "memory/": topic files.
- "AGENTS.md": Orca-owned.
- "CLAUDE.md": "@AGENTS.md".
- "skills/": the bot's skills.
- "avatar": the avatar asset.
- "import/": imported material.

Key files: src/main/bots/bot-home.ts (botHomeFolder, generatedBotHomeFiles, BotHomeFilesystem).

## Lifecycle

All mutations serialize on one controller queue.

- Create: newBotRecord -> unique name/folder -> allocate home -> save -> flush store -> notify.
- The Home Chat is opened, or replaced when it is gone or runs another CLI, carrying queued messages and the Home name.
- firstRun stays true until SOUL.md is written.
- paused blocks new conversations.
- Delete removes automations first, then the folder workspace and home tree, then the record.

Key files: src/main/bots/bot-controller.ts (BotController, create, update, setHome, delete, serialize); bot-controller-store.ts (persistBotStore flushes without debounce so a crash cannot resurrect a deleted bot); bot-new-record.ts; bot-chat-session.ts; bot-home-lifecycle.ts (botHomeLifecycle.open/replace); bot-chat-delivery.ts; bot-run-turn-watch.ts (BotTurnWatch, outcomes removed/edited/shared/unattributed/unread); bot-background-run.ts (runGate, wake gate, sleep handling).

## Job intake and routing

External connector conversations (Slack, Linear, GitHub, Discord, Google) are mapped by a link store keyed by (source, externalId) to a bot, session or pane.

- A thread keeps the chat it started.
- A DM goes to the bot's current Chat, which answers whoever wrote last.
- Each prompt's audience is decided from the journal opener: "conversation" only when the opening message is that conversation's own stamped delivery, else "orca" (most restrictive).
- Bot chat replies are refused because a Chat has no single conversation mid-turn.

Automations add event triggers; groups add remote asks.

Key files: src/main/external-conversations/external-conversation-bots.ts (botChatFor, botReplyRefusal); external-conversation-link-parser.ts (ExternalConversationLinkSchema, linksOf); external-conversation-place.ts (nameLinkedPlace); external-conversation-prompt-audience.ts (promptRaisedBy, promptAudience); connector-post-attempts.ts; slack-mirror.ts.

## Memory

Memory has three layers: SOUL.md is identity, MEMORY.md is long-term memory, and memory/*.md are topics.

Every session in the home is preambled with both files plus the workflow rules. MEMORY.md writes are compare-and-swap with 3 rewrite attempts on the bot's queue, and they land in memory history. At turn end a tag restores facts a write lost. Only Settings, Forget and Undo remove facts. Nightly Tidy-up consolidates after 3 AM by default.

Key files: src/main/bots/bot-memory-record.ts (change, forget, undo, tagBotMemoryFile, hostBotMemoryRecord); bot-preamble.ts (loadedBotMemoryLines, BOT_MEMORY_SEARCH); src/shared/bots/bot-memory-lines.ts.

## Automations

An Automation is a stored schedule or event record that launches an agent run in a workspace or a bot.

- Bot automations carry a bot target and may be event-only.
- A once wait runs on its first event or by a time, then deletes itself.
- Scheduler ownership is local host, SSH bridge or remote host.
- Missed runs use run_once_within_grace.
- A run's turn starts before its prompt is sent, and the run watches its own turn to completion.

Automation shape: { id, name, prompt, precheck, agentId, bot?: AutomationBotTarget, on?: AutomationEventTrigger[], once?: AutomationOnce, rrule, dtstart, timezone, enabled, nextRunAt, schedulerOwner, workspaceMode, missedRunPolicy, ... }.

Key files: src/shared/automations/automation-definition.ts; src/shared/bots/bot-automation-rows.ts; bot-automation-when.ts; src/main/bots/bot-automation-sessions.ts; bot-automation-agent-sync.ts; bot-automations-removal.ts.

## Groups and cross-computer

A group room threads messages across member bots, including bots on paired computers.

- A post records remote asks per member with state sending, sent, failed or unknown.
- Answers from remote members are fed back as named context lines capped at 16k code units.
- Worker dispatch ids come from the worker relation, never stored on the message.

Documented rules: at least one bot on the hosting computer, distinct names, mention a remote bot to reach its computer, phones and paired windows cannot post into a group with remote members, and images do not reach remote members.

Key files: src/shared/bots/bot-group.ts; bot-group-schema.ts (BotGroupTurnSchema, BotGroupRemoteAskSchema); bot-group-remote-context.ts (remoteMemberAsked, remoteAnswerLines); federation DB under src/main/runtime/orchestration/db/federation/*.

## Bot, session, worker, worktree

These are four distinct layers:

| Layer | What it is |
|---|---|
| Bot | A record plus a home folder, identity and memory. |
| Session | A native agent session. The bot's Home Chat is one, running in the home workspace. |
| Worker | A dispatch in the orchestration DB, owned per dispatch by BotDispatchOwners. A group turn reads workerDispatchIds from that relation. |
| Worktree | An isolated git checkout. Handed paired workspaces link a bot to ordinary worktrees. |

The bot's home is an ordinary folder workspace in the hidden Bots project group, and home workspaces are resolved by folder workspace id.

Key files: bot-dispatch-owners.ts; src/shared/bots/bot-homes.ts (botOfHomeWorkspace, isBotHome, sortBotsBySidebarOrder); bot-chat-session.ts (botWorkspaceSelector); src/shared/bots/bot-connector-entries.ts.

## Configuration surface

Configuration is split between the per-bot home and the app store.

Per-bot home: bot.json (id, name, agent, avatar fields), SOUL.md, MEMORY.md, memory/, AGENTS.md (Orca-owned), CLAUDE.md (@AGENTS.md), skills/, avatar, import/.

App store: bot records, conversation links, groups, automations.

Settings UI tabs evidenced by the docs: Bots, Connectors, Automations, Look around, and permissions/approval ("Ask for approval").

Key files: src/main/bots/bot-home.ts (botHomeFolder, generatedBotHomeFiles, BotHomeFilesystem).

## What this means for us

Our substrate is OpenCode sessions plus subagents, board tasks with worktree isolation, and memo (SOUL rules, semantic memories, skills). A bot maps naturally onto these pieces.

| Orca concept | Our equivalent |
|---|---|
| Bot record | Does not exist yet; would be a small record alongside the workspace. |
| Home folder (bot.json, SOUL.md, MEMORY.md, memory/) | A folder workspace; memo already owns SOUL and memory. |
| Home Chat session | An OpenCode primary session in that workspace. |
| Connector routing (Slack, Linear, GitHub, Discord, Google) | Connector link store does not exist yet. |
| Automations | The automation tool for schedules. |
| Worker in a worktree | Board task with worktree isolation. |
| Groups and cross-computer | Does not exist yet. |

What we can reuse now: memo for SOUL and memory, the board for dispatch, worktrees for isolation, and the automation tool for schedules. What does not exist yet: the bot record, per-bot home, connector link store, groups, and cross-computer federation.

Adoption order:

1. Define the bot record and a per-bot home workspace holding bot.json, SOUL.md, MEMORY.md and memory/, reusing memo for identity and memory.
2. Open a Home Chat session in that workspace and preamble it with the home files.
3. Route connector conversations through a link store, and dispatch code work as board tasks in isolated worktrees.
4. Add automations for scheduled and event triggers, then groups and cross-computer federation last.

## Open questions

- Exact line numbers were unavailable for the referenced source files.
- The settings tab sources were not located; the tab list comes from the docs, not the code.
- Federation internals were only seen through imports, so the group and cross-computer behaviour is inferred from those surfaces.
- The bot.json field subset and the AGENTS.md preamble are summarized, not verbatim.
- Not covered in the source: how remote asks are retried after a failed state, and how group context lines are prioritized when they hit the 16k cap.
