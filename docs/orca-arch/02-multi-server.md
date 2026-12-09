# Orca Multi-Server Model

Orca separates a long-lived server process from thin clients. The server owns all durable state and the clients only render it and send input. This document covers the runtime, the CLI, ownership boundaries, pairing, run modes, the RPC protocol, transports, MCP configuration per host, and data ownership.

## Runtime server

"orca serve" starts the runtime without a desktop window. The service entry point is "src/main/runtime/orca-runtime.ts", which defines "OrcaRuntimeService". The runtime is organized into subdirectories "workspaces", "terminal", "agent-session", "session-tabs", "hosts", "rpc", "client", "events", and "persistence".

The RPC layer lives at "src/main/runtime/rpc/server/runtime-rpc.ts" and "runtime-rpc-lifecycle.ts". "RuntimeRpcLifecycle" extends "RuntimeRpcWebSocketDispatch" (anchor "runtime-rpc-lifecycle.ts:17"). Client-side runtime state is maintained in "src/main/runtime/client/runtime-client-state.ts" and "runtime-subscription-registry.ts".

The runtime is the single source of truth for every connected client, so the same process serves a desktop window, a browser, or a phone at once.

## CLI surface

The CLI contract is "src/cli/specs/serve.ts", which exports "SERVE_COMMAND_SPECS". "orca serve" accepts these flags:

| Flag | Purpose |
| --- | --- |
| "--port" | Listen port, default 6768, falls back if taken |
| "--bind <ip>" | Bind address |
| "--pairing-address <host>" | Host used in the pairing offer |
| "--allow-public" / "--refuse-public" | Permit or forbid public addresses |
| "--mobile-pairing" | Enable mobile pairing |
| "--no-pairing" | Disable pairing |
| "--grant-desktop-control" | Grant desktop control |
| "--project-root" | Project root override |
| "--recipe-json" | Recipe input for cloud VM mode |
| "--supervise" | Supervised run mode |
| "--force" | Force the operation |
| "--reclaim-stale-lock" | Reclaim a stale runtime lock |
| "--data-root" | Data directory override |
| "--yes" | Assume yes on prompts |

"orca serve" accepts localhost, LAN, and Tailscale addresses. Public addresses are allowed only with "--allow-public" and never with "--refuse-public".

## What the server owns

The server keeps the projects, worktrees, terminals, tabs, provider accounts, and agent sessions. Clients are the UI and input.

On an SSH host, only Orca's list of projects, tabs, and terminals moves to the host. The editor, diffs, and UI stay on the laptop.

## Clients and pairing

All clients are thin: they render and send input. Each paired client gets a separate revocable token. Active links are listed under Settings -> Remote Orca Servers -> Share this computer.

- Revoking a link disconnects the device immediately and revokes links it created.
- Creating another link replaces the previous unused link.
- Already-paired clients keep their grants until revoked.
- The access link is a secret.

Pairing administration is owner-local. "src/main/runtime/rpc/core.ts" defines "PairingAdminRpcContext" with the note that only the host owner's local transport provides pairing administration. The CLI commands are "orca pair", "orca pair devices", and "orca pair revoke <id>". Paired clients cannot create offers; the host user can.

Mobile pairing is implemented in "src/main/runtime/rpc/server/runtime-rpc-mobile-pairing.ts" as "RuntimeRpcMobilePairing". It mints mobile offers and handles rotation and supersession, device-registry persistence, Relay binding, and local-only versus automatic connection modes. Mobile methods are restricted by "runtime-rpc-mobile-method-allowlist.ts" and routed by "runtime-rpc-mobile-method-routing.ts". Per-device tokens and E2EE work around React Native's inability to pin self-signed TLS certificates ("e2ee-keypair.ts", "mobile-e2ee-authenticated-device.ts"). Relay is optional: LAN or tailnet unless "--relay" is given, and Relay requires the host to be signed in.

Auth boundaries distinguish the local owner (Unix socket or named pipe), the paired device ("callerScope", "RpcCallContext.caller", "pairedDeviceId"), and the delegated phone ("pairedDeviceParentId"). Navigation is keyed by revocable device identity, never by bearer token or socket id. Device key registration and rotation are bound to the authenticated socket.

## Run modes

The run modes are documented in "docs ways-to-run.mdx":

| Mode | Behavior |
| --- | --- |
| Local | Desktop machine, in-process runtime, local socket |
| SSH target | Remote host you own; laptop Orca drives it over SSH and installs a managed server on first connect; git worktree and agents run remotely; editor, diff, and UI stay local; reconnects and replays scrollback |
| Remote Orca Server | Machine running Orca desktop or "orca serve"; server owns projects, worktrees, terminals, agent processes; laptop, browser, or phone pair over Tailscale, LAN, SSH forward, or reverse proxy; WebSocket RPC; mobile may use Relay; server survives laptop sleep |
| Cloud VM | Disposable VM or sandbox per workspace; recipe "orca.yaml" plus lifecycle scripts; BYO provider; connection is either Orca server (recipe starts "orca serve" and returns a pairing URL) or SSH |

Mixing modes in one install is supported.

## RPC protocol

The request and envelope shapes are:

- "RpcRequest { id, authToken, method, params?, orchestrationContractVersion?, orchestrationRequestId?, compatibilityInvocationId?, expectedRuntimeSource?, executionHost?, binaryChannel?, binaryChannelCapabilities? }"
- "RpcSuccess { id, ok: true, result, streaming?, _meta: { runtimeId } }"
- "RpcFailure { id, ok: false, error: { code, message, data? }, _meta: { runtimeId } }"
- Mobile shape: "{ id, deviceToken, method, params? }" ("mobile/src/transport/types.ts:11")

"defineMethod" and "defineStreamingMethod" in "core.ts" declare a permission, share, a Zod params schema, optional startup requires, and a handler. "buildRegistry" rejects duplicates and requires orchestration methods to have an access check. Streaming methods call "emit(result)" repeatedly, and success envelopes carry "streaming: true". Subscription families exist for "terminal.subscribe" and "session.tabs.subscribe".

Events flow through "event-listener-fanout.ts", "revisioned-state.ts", and "runtime-listener-delivery.ts". Clients subscribe via "runtime-subscription-registry.ts", and state is revisioned and re-projected per client.

## Transports, backpressure, reconnect

Transports:

- "unix-socket-transport.ts" for a Unix socket or Windows named pipe.
- "websocket/ws-transport.ts" plus "ws-fallback-port-store".
- "relay-transport.ts" for relayed mobile.

Binary terminal frames ride side channels ("runtime-binary-channels.ts"), outside JSON-RPC.

Long poll and backpressure are handled in "runtime-rpc-long-poll.ts": "KEEPALIVE_INTERVAL_MS = 10_000"; "LONG_POLL_CAP = 16" (half the 32-connection budget, overflow returns "runtime_busy"); "AGENT_WAIT_LONG_POLL_CAP = 16"; "ASK" reserves 50%; "orchestration.ask" may block up to about 600s.

Reconnect and failure handling is socket-scoped: cleanup tracks "connectionId", "subscriptionRegistrationVersion", and the request signal or "AbortSignal", and long polls abort on disconnect. The lifecycle transport always replies to unexpected throws with an error envelope, recovering the request id best-effort. On the client, users see a reconnecting status chip, replayed scrollback, and full-screen panes restored from the rendered frame. Paired tabs persist across desktop restarts, and phone terminals survive "orca serve" restarts. "RuntimeRpcState" and "runtime-client-disconnect.ts" manage disconnect state, and mutation receipts provide idempotent replay.

## MCP servers per host

MCP configuration is one list per host. Each computer or Remote Orca Server running agents keeps its own list, and a host picker selects it. A host with none offers Copy from this computer, which copies addresses and commands but not saved values or sign-ins.

- Orca signs in once for an OAuth-capable server and every agent uses that sign-in. The per-server menu has Sign in again and Sign out.
- There is a per-agent switch for each installed agent. Some agents only read their own MCP file (Grok, Cursor, Droid, Antigravity "agy"), so Orca asks before writing.
- A per-workspace checklist includes Workspaces added later with All but ... and Only ... options.
- Bots: Your MCP servers is off by default, and turning it off revokes host server access immediately.
- Command servers: "orca mcp connect <id> --agent <agent>", "orca mcp exec", and "orca mcp env" (hidden stdio and env wrappers written into agent configs). There is an optional Share one process across agents.
- "orca mcp list --json" reports IDs, names, transport, source plugin keys, agent exclusions, and workspace assignment counts.
- Repo-defined ".mcp.json" and ".cursor/mcp.json" appear read-only under Settings -> Repository.

## Data ownership

Server-owned truth: projects, worktrees, terminals, tabs, provider accounts, agent sessions, workspace session state, layout, MCP host config, and pairing identity and device registry. This is rooted at the runtime "userDataPath" or "--data-root", with identity backups under "orca-identity-backups".

Persistence domains live in "src/main/persistence/": profile-state, restoring-sessions, terminal-topology, tracking-repos, preferences, scheduling-automations, "window-session-write.ts", and "request-write-scope.ts".

Client-owned: rendering, input, and view-local state. The server publishes settings and workspace-view changes, and clients mirror revisioned state ("agent-list-verdict-mirror.ts"). Client-hosted browser pages can be persisted and rehydrated server-side. Multiple paired clients share one server but can hide other clients' workspaces, and server deletions disappear for every client.

## What this means for us

Our deployment is one local OpenCode server (service pid in "service.json") with the desktop GUI attached, all MCP servers in one "opencode.json", no pairing, and no multi-host.

Orca's split is server-owned state plus thin clients with per-device revocable tokens.

| Concern | Our deployment | Orca model |
| --- | --- | --- |
| Servers | One local server | Many servers, one per host |
| Clients | Desktop GUI attached | Thin clients: desktop, browser, phone |
| Pairing | None | Per-client revocable tokens |
| MCP config | One "opencode.json" | One list per host |
| State | Server-owned, local | Server-owned, "userDataPath" or "--data-root" |

A second-host extension for us would need a transport to the second host, per-client pairing, per-host MCP config, and shared worktree and session state.

A minimal path:

1. Add a transport to the second host so a client can reach a remote runtime.
2. Introduce per-client pairing so each device holds a separate revocable token.
3. Split MCP configuration per host so each runtime keeps its own list.
4. Share worktree and session state across hosts so projects and tabs stay consistent.

## Open questions

Line numbers are given only where grep_app returned anchors: "runtime-rpc-lifecycle.ts:17" and "mobile/src/transport/types.ts:11". The repository moves fast, so most internals are cited by path only. "docs" and "src/cli/specs" are the stable anchors for behavior and flags.

Open questions:

- How the hosts subdirectory reconciles state between an SSH target and a Remote Orca Server.
- How relay binding interacts with per-device E2EE keys during rotation.
- How workspace hiding between paired clients is persisted and scoped.
- Whether a second-host transport for OpenCode can reuse the existing WebSocket RPC shape.
- Not covered in the source: exact conflict resolution when two hosts edit the same worktree.
