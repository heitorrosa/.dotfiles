# 08 Tools, MCP and the server RPC

## Overview

Orca is an Electron/React desktop app. This document covers the agent-facing tool surface, the MCP servers Orca injects, the permission model, the RPC registry and access control, request dispatch and long polling, staged replies and WebSocket transport, device pairing with end-to-end encryption, and the persistence domains.

The material comes from a deep read-only study of stablyai/orca@main (43,397 files). All line refs are paths under the repo root. Built-in agent tools are the external CLIs' own surface; Orca's repo does not define them.

## Tool surface per agent

| Claim | Evidence |
|---|---|
| Agents bring their own built-in tools (Read/Edit/Bash...); Orca only injects MCP servers into each CLI's config | src/main/mcp-servers/session-mcp-tools.ts:1-4 |
| A session gets the bot's own MCP servers (in the bot's home folder) plus the host's MCP list, filtered by agent and workspace; host servers only when the bot is opted in | src/main/mcp-servers/session-mcp-launch.ts:1-3, :84-146 |
| Host list is read per agent/workspace/folder with digests and an epoch; changes are detected by epoch/workspace or ignored deliveries | session-mcp-launch.ts:49-75, :168-182 |
| Own server name wins over the host's; saved headers/sign-ins become an Orca relay origin+token so secrets never reach argv/env/config; command servers run once per session | session-mcp-tools.ts:1-4, :69-147 |
| Agents whose MCP files Orca knows: claude, codex, opencode, gemini, copilot, pi, grok, cursor, droid, amp, antigravity | src/main/mcp-servers/agent-files/agent-mcp-config-locations.ts:11 |
| For Grok/Cursor/Droid, Orca writes an entry running "orca mcp connect <serverId> --agent <agent>", pinned by ORCA_USER_DATA_PATH; on Windows .cmd launchers run via cmd /c | mcp-agent-file-entry.ts:15-26 |
| Bot tools CLI distinguishes a bot's own tools from inherited tools; only Claude/Codex configs are read for inheritance | src/cli/bots/bot-tools.ts:1, :37-58, :113 |

## Permissions

| Claim | Evidence |
|---|---|
| AgentPermissionMode is 'yolo' \| 'manual' \| 'mixed'; YOLO args map claude/claude-agent-teams/openclaude to --dangerously-skip-permissions; resolver: no args=manual, args==yoloArgs=yolo, else mixed | src/shared/tui-agent-permissions.ts |
| Claude structured sessions become bypassPermissions only when agentDefaultArgs requests bypass | src/main/claude/claude-structured-permission-mode.ts |
| Approving a worker requires a person unless a reason is given and coordinatorApprovalsEnabled; denying is allowed to agent or person; "person" is transport-proven (desktop IPC, phone pairing, paired window capability), never the orca CLI | src/main/runtime/rpc/methods/orchestration/access/worker-approval-access.ts:11-57 |
| Teammate/bot-share callers are admitted by method class (workspace tier) or share decision; host-window access is refused with a fixed message | src/main/runtime/rpc/callers/rpc-caller-scope.ts:21-85; src/main/runtime/rpc/dispatch/rpc-request-admission-prologue.ts:45-46, :130-160 |
| Approval UIs/handlers span mobile, renderer, terminal worker approvals, Codex MCP/file-change approvals, Claude plan-approval mode | src/main/runtime/orchestration/workers/approvals/*; src/main/codex/structured/prompts/codex-mcp-tool-approval.ts; src/main/claude/structured/permissions/claude-plan-approval-mode.ts |

## RPC registry and access control

Method families (directories under src/main/runtime/rpc/methods): accounts; agent-conversations; agent-hooks; agent-launch; artifacts; automations; browser; client-events; client-state; clipboard; computer; connectors; emulator; files; history; host-management; integrations/{jira,linear}; link-preview; mobile-delivery; native-chat; notifications; orcad; orchestration/{access,federation,gates,messaging,runs,structured-workers,worker/{fleet,follow-up,observation,output,release,start/{admission,launch,placement,readiness},stop}}; paired-server-asks; pairing; plugins; preflight; projects; reference; session-tabs; sidebar-inputs; skills; source-control/{bitbucket,git,github,gitlab,reviews}; speech; ssh; structured-sessions/{attachments,catalog,conversation,creation,history,identity,protocol,subscriptions}; terminal; updater; workspace-layout; workspace-ports; workspaces; plus mcp-servers and bots at the methods root.

| Claim | Evidence |
|---|---|
| Registry merges core + bot + service methods; lazy groups load by method prefix with exact and streaming name sets | src/main/runtime/rpc/methods/rpc-method-registry.ts:97, :129, :204; lazy-rpc-method-groups.ts:12 |
| Identity is transport-proven, never params: local-cli, desktop, or paired-device (agent flag marks the CLI using a device pairing) | src/main/runtime/rpc/callers/rpc-caller-identity.ts:1-57 |
| Eight permissions: workspace, desktop-control, accounts-admin, settings-write, skills-admin, pairing-admin, host-admin, device-self; paired clients only get workspace/settings/accounts/skills/host/device-self by default, desktop-control only if granted | rpc-caller-scope.ts:7-85; rpc-method-permission.ts:4-29 |
| Mobile callers are checked against a method allowlist; bot-share callers by teammate method class/share; owner defaults to allowed | rpc-caller-scope.ts:56-85 |

Not verified: RPC_METHOD_PERMISSIONS entries were seen as a table name only; per-method permission assignments were not audited.

## Dispatcher, admission and long poll

| Claim | Evidence |
|---|---|
| Dispatcher admits, then runs unary or a streaming emitter; context carries caller, scope, capabilities, pairing, device self, binary stream/message handlers | src/main/runtime/rpc/dispatcher.ts:44-274; core.ts:116-145 |
| RpcRequest fields: id, authToken, method, params, orchestration ids/evidence, expectedRuntimeSource, executionHost, binaryChannel(+capabilities); responses are RpcSuccess{ok,result,streaming?,_meta} or RpcFailure{ok:false,error{code,message,data?}} | core.ts:95-135 |
| Streaming/subscriptions: streaming methods are declared per lazy group (session.tabs.subscribe, terminal.subscribe, agentSession.subscribe, workerApprovalsSubscribe, browser/clientHost etc.); a subscription registration version prevents an unsubscribe from retiring a newer registration | lazy-rpc-method-groups.ts:88-89, :201, :213-217, :241-243; core.ts:95-101; dispatcher-stream-options.ts:59-61 |
| Long poll: cap 16 (half of 32 connections; overflow runtime_busy), agent-wait cap 16, keepalive 10s, shares ask 0.5 / browser-host 0.5 / specialized 0.75; methods are classified (waits for launch/workerStart/terminal.wait, agent.wait as agent-wait, orchestration.ask as ask) | src/main/runtime/rpc/server/runtime-rpc-long-poll.ts:5-94 |

Admission runs before execution, so a request reaches the dispatcher only after its caller and scope checks pass. The long-poll caps and shares above are the concurrency limits for parked requests.

## Staged replies and WebSocket transport

| Claim | Evidence |
|---|---|
| Backpressure: oversized replies become staged parts; max staged bytes is 2x one reply max; 60s idle expiry; 4 caller reads per device; slicing keeps surrogate pairs whole; if it cannot stage, RpcFailure RUNTIME_RPC_REPLY_TOO_LARGE with a size message | src/main/runtime/rpc/server/runtime-rpc-staged-replies.ts:18-216; runtime-rpc-reply-size-limit.ts:12-38 |
| WebSocket transport (mobile over LAN): 15s heartbeat, 3 missed probes reap the socket, 10s pre-auth timeout, 128 WS / 256 TCP connections; auth is per-device tokens and E2EE runs above it | src/main/runtime/rpc/transports/websocket/ws-transport.ts:1-42; remote-runtime-server-heartbeat.ts:5-110 |
| WS dispatch revalidates the device on every request, handles bot-share sockets, admits staged replies, forwards relay requests only to a configured execution host | src/main/runtime/rpc/server/runtime-rpc-websocket-dispatch.ts:29-220 |

## Pairing, device tokens and E2EE

| Claim | Evidence |
|---|---|
| Tokens are per device and revocable; stored hashed, compared in constant time; plaintext is stripped before writing orca-devices.json | src/main/runtime/rpc/server/pairing/device-token-hash.ts:4-83 |
| DeviceRegistry mints only after durable save, coalesces re-advertisement onto one pending offer with identical grants, supports delegated phone children, and adopts external file edits | src/main/runtime/rpc/server/pairing/device-registry.ts:44-164 |
| Pairing tickets are single-use with a 10-minute window; exchange token is promoted to the device token; forked browser keys retire the old ticket | src/main/runtime/rpc/server/pairing/pairing-ticket-exchange.ts:20-122 |
| E2EE keypair is loaded or created; on an unreadable file it refuses to regenerate (that would unpair every device and lose old-message decryption) | src/main/runtime/rpc/server/pairing/e2ee-keypair.ts:1-74 |
| Channel handshake states awaiting_hello/awaiting_auth/ready, handshake deadline error 4002, max 5 consecutive decrypt failures | src/main/runtime/rpc/mobile/e2ee/e2ee-channel.ts:36-111 |
| E2EE v2: nacl.box shared secret, transcript hash, HKDF key schedule, per-direction keys and monotonic counters, context binding, AES-256-GCM preferred else XSalsa20-Poly1305, frame size bounded | src/main/runtime/rpc/mobile/e2ee/mobile-e2ee-v2-desktop-session.ts:28-158 |

## MCP host and bridges

| Claim | Evidence |
|---|---|
| The host's MCP list is a bot-tools file in its own folder; each entry carries id, agents, workspaces and shared-process choice in extra keys; agentFiles records which agents' own files Orca may write | src/main/mcp-servers/mcp-host-list.ts:1-3, :98-102 |
| Each server has a workspaces array merged with mergeMcpServerWorkspaces; the launch key is mcpServerWorkspaceKeyOf(workspaceId) | mcp-host-list.ts:8-15; session-mcp-launch.ts:112 |
| Per-host isolation: every Orca instance is scoped by userDataPath; entry names carry folder name + 6 hex of sha256(path); TOML blocks use BEGIN/END ORCA MCP SERVERS markers | mcp-agent-file-entry.ts:15-72 |
| OAuth is shared through the bot-tool OAuth modules (discovery, record, tokens, sign-in, scope, revoke) and host sign-in; credentials key by folder with a fingerprint | src/main/bots/tool-oauth/*; mcp-host-list.ts:143-149 |
| Bridging: HttpBridge speaks stdio to the agent and Streamable HTTP upstream, replays the handshake on a fresh session after a failed send (Orca restart/relay move); 30s handshake timeout, 2s best-effort session termination | mcp-http-bridge.ts:24-28, :63-104; mcp-http-bridge-protocol.ts:23-32 |
| Shared-process MCP servers are passed into the session tool set | session-mcp-tools.ts:88 |

## Persistence domains

| Domain | What lives there |
|---|---|
| profile-state/{database, documents, document-parts, backup, recovery, access, startup, writer, legacy-json, offline-access} | the profile's authoritative state DB, documents and their parts, backups, recovery, write authority |
| loading-store/{profile-loading, profile-writing, profile-preferences, workspace-sessions, workspace-lineage, worktree-metadata, terminal-bindings, ssh-state, project-catalog, automation-state, bot-state, github-cache} | hydrated/saved profile state, preferences, workspace/session lineage, worktree meta, terminal/SSH bindings, catalogs, automation and bot state, GitHub cache |
| migrating-orcad-catalog/{source/{sessions,worktrees,scrollback,automations,clients,dormancy,catalog}, destination, blob-transfer, catalog-commit, cutover-journals, path-rewrite, retained-source, terminal-history} | one-time Orca catalog migration: sources, blob moves, path rewrites, cutover journal, retained source |
| moving-wsl-projects/{manifest-scope, quiescence, execution, orchestration, terminal-state, desktop-state, startup, cutover-recovery} | moving a WSL-backed project safely with quiesce/execute/cutover recovery |
| terminal-topology/{command-application, pane-admission, pane-moves, pane-ownership} | terminal layout/topology writes |
| applying-settings, leasing-ssh-ptys, preferences, restoring-sessions, scheduling-automations, tracking-repos | settings application/migrations, SSH PTY leases and tombstones, UI preferences, session restore, automation scheduling, repo tracking |

Root files include atomic-snapshot-writer.ts, profile-save-domains.ts, profile-shutdown-checkpoint.ts, request-write-scope.ts, workspace-session-domains.ts, window-save-view.ts, window-session-write.ts.

## The RPC method inventory

The registry declares 1272 unique methods across about 85 families: 1231 literal declarations plus 41 imported constants resolved at the registry boundary (src/main/runtime/rpc/methods/rpc-method-registry.ts:97, :204). 36 methods are streaming, declared with defineStreamingMethod (src/main/runtime/rpc/core.ts:301) and classified per lazy group (lazy-rpc-method-groups.ts:12). Workspace is the permission for 1026 of the 1272; the rest need an administrative scope (src/main/runtime/rpc/callers/rpc-method-permission.ts:4-21). Caller identity is transport-proven, never taken from request params (src/main/runtime/rpc/callers/rpc-caller-identity.ts:1-57).

The top 12 families by method count (counts recounted from src/main/runtime/rpc/callers/teammate-method-classes.json; permissions from the method declarations):

| Family | Methods | Permissions declared |
|---|---:|---|
| bots | 169 | workspace; accounts-admin |
| browser | 129 | workspace |
| orchestration | 65 | workspace |
| agentSession | 64 | workspace |
| accounts | 57 | accounts-admin; workspace |
| git | 56 | workspace |
| github | 55 | workspace |
| terminal | 47 | workspace |
| files | 44 | workspace |
| google | 44 | workspace |
| linear | 43 | workspace; accounts-admin |
| jira | 28 | workspace |

The eight permission scopes are defined at src/main/runtime/rpc/callers/rpc-method-permission.ts:6-24 and granted per caller by src/main/runtime/rpc/callers/rpc-caller-scope.ts:56-86.

| Scope | What it allows | Paired runtime default | Evidence |
|---|---|---|---|
| workspace | Projects, worktrees, terminals, files, git, browser, orchestration and integrations; equals running commands as this host's user | Granted | rpc-method-permission.ts:5-7; rpc-caller-scope.ts:40-47 |
| desktop-control | Drives this machine's own desktop: clicks, keys and app state outside Orca | Only with a pairing-time grant | rpc-method-permission.ts:8-9, :23-26; rpc-caller-scope.ts:39 |
| accounts-admin | Adds, removes or switches agent and integration accounts and their credentials | Granted | rpc-method-permission.ts:10-11; rpc-caller-scope.ts:43 |
| settings-write | Changes Orca settings | Granted | rpc-method-permission.ts:12-13; rpc-caller-scope.ts:42 |
| skills-admin | Installs, publishes or removes agent skills | Granted | rpc-method-permission.ts:14-15; rpc-caller-scope.ts:44 |
| pairing-admin | Pairing offers, relay credentials and push registration for paired devices | Never granted | rpc-method-permission.ts:16-17; rpc-caller-scope.ts:39 |
| host-admin | Updates, managed servers, SSH connections, plugins and network tunnels on this host | Granted | rpc-method-permission.ts:18-19; rpc-caller-scope.ts:45 |
| device-self | Changes only the caller's own paired-device credential, never another device's | Granted | rpc-method-permission.ts:20-21; rpc-caller-scope.ts:46 |

A paired runtime client therefore holds workspace, settings-write, accounts-admin, skills-admin, host-admin and device-self by default; desktop-control only when granted at pairing; pairing-admin never (rpc-caller-scope.ts:38-47). Relay admission refuses pairing-admin and desktop-control, and any method under the pairing. or mobileRelay. prefix, before any caller check (src/main/runtime/rpc/server/runtime-client-relay-admission.ts:21-26, :69, :84-85).

Not verified: 26 methods have no resolved permission in the source report.

## Open questions

- Exact RPC method-name inventory per family was not enumerated line by line; the family list comes from the methods tree, names from lazy-group files.
- RPC_METHOD_PERMISSIONS entries were seen as a table name only; per-method permission assignments were not audited.
- Not read: mobile relay server internals, cloud relay contract, renderer app surfaces, host-oauth refresh, Codex permission internals beyond approval files.
- The concrete tool names Orca's own MCP servers expose to agents were not enumerated.
- Built-in agent tools are the external CLIs' own surface; Orca's repo does not define them.
- The t-mxeymdv2-71fb RESULT was not on the board when this section was written; per-family counts were recounted from teammate-method-classes.json (1281 names) and can differ from the reported 1272 snapshot.
- 26 methods had no resolved permission in the source report and remain Not verified.

Source research task: t-mxevs61a-b7c6 plus t-mxeymdv2-71fb. Sources: raw.githubusercontent.com/stablyai/orca@main file reads listed above; GitHub trees API for the repo layout. Confidence: High for paths/signatures cited, Medium for the aggregate method-family list, Low for anything not read.
