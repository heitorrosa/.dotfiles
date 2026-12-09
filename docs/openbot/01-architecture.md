# OpenBot architecture

## Overview

OpenBot is a local-first, multi-agent workspace: an Electron plus SolidJS desktop app that runs Codex, Claude and Grok-class agent CLIs on your own computer, with web, iOS/Android and a Chrome side-panel extension.

Your computer is the host and the source of truth. A Team API plus the sync protocol serve clients, while Signal/TURN relays provide remote sessions across regions. A Cloudflare-based Account API handles accounts, hosted servers, marketplace and status.

Hosting spans managed servers, self-hosted Linux servers, Docker, Umbrel and AWS ECS. This doc is about OpenBot only.

Package facts: name openbot, productName OpenBot, version 0.81.3, private ESM, Bun workspaces over apps/* packages/* remote/api, SolidJS 2.0.3, Kobalte 2.0.0-alpha.0, Electron 45, license PolyForm-Noncommercial-1.0.0, repo nightly-labs/openbot.

Repo layout is apps/* packages/* remote/api plus build outputs (structure.md). Shared protocol lives in packages/contracts.

## Product and clients

Clients: the Electron desktop host, a web client, an iOS/Android app and a browser extension (ARCHITECTURE.md).

Web client (web-client.md): the /app browser client offers the shared chat UI, email sign-in, host connection, files, agent actions and browser viewing. It uses cookie-only auth plus an X-OpenBot-Browser header and a short Signal ticket. It allows one tab per host, 10 MB upload and download, inline media at 2 MB for images and 10 MB for MP3-MOV. HTML preview is sandboxed with allow-scripts and never allow-same-origin. It has no remote desktop, no push and no offline mode, and there is a list of desktop-only features.

Side panel (side-panel.md): the browser extension side panel UI with per-tab agents.

Browser integration (browser.md): extension, tabs, CDP and browser-view streaming.

Store assets: screenshot specs are Google Play phone 1389x2778; App Store iPhone 1284x2778 and iPad 2752x2064; Chrome Web Store 1280x800, icon 128x128, promo tiles 440x280 and 1400x560.

i18n.md covers translation catalogs and locale JSON, adding a language, interpolation and plural rules, and per-locale what's-new files.

Glossary vocabulary (glossary.md): host, agent, channel, conversation, routine, workflow, skill, plugin, Signal, Team API, sync, hosted server, remote session.

## Process model

The Electron host is split into main, preload and renderer processes (ARCHITECTURE.md).

Main process services (main-process-design-notes.md): windows, IPC, updater, tray, security posture (contextIsolation and sandbox), single instance, protocol handlers and GPU handling.

The host is the source of truth, the Team API serves it, Signal relays remote sessions, and the Account API (Cloudflare) fronts accounts and hosting.

Servers and hosts (servers.md): the server/host model covers local, remote and hosted, connection types and the server rail.

Host state (host-state-durable-object.md): a per-host Durable Object with storage, hibernation and alarms. host-truth-shadow.md covers host truth versus shadow projections and reconciliation. session-truth.md covers session ownership, resume and reconnect.

Events (events.md): the event log and projections, plus the event-control channel wire format.

The preload API surface beyond the security posture above is Not verified.

## Agent runtime and providers

agents.md: the agent model covers profiles, runtime, tools, per-agent queues and message logs, and settings.

providers.md: provider runtimes and the model catalog, CLI versus API, auth, and the runtime blocklist.

provider-live-e2e.md: opt-in live provider tests that need API keys and env vars, with a command matrix.

provider-terms.md: third-party provider terms and CLI redistribution limits, with license notes.

skills-and-plugins.md: skills (SKILL.md) and plugins, with discovery, install and admin.

Exact runtime internals beyond these docs are Not verified.

## Conversations channels and messaging

channels-and-messaging.md covers the channel data model and messaging adapters (Slack, Telegram, Discord, webhook).

messaging.md covers channels and messaging across Slack, Telegram, Discord and generic webhook, message projection, channel-meta sync and bot setup.

Message-log cursor ordering is described under sync below (sync_message_changes sequence).

## Routines automation and webhooks

automation.md: routines and workflows; triggers (schedule, webhook, event); the routine editor; webhook routines capped at 64 per host; agent tools openbot.create_webhook_routine and update_webhook_routine; routines only run while the computer is awake.

webhooks.md: webhook routines are signed JSON POSTs, 64 per host, secret whsec_<44 chars>, with agent tools to create and update webhook_routine, JSON Pointer filters, and headers X-OpenBot-Timestamp, Delivery-Id and Signature (HMAC of timestamp.deliveryId.body). Responses are 202/200/400/401/404/413/415/429/503, body limit is 512 KiB, receipts last 7 days, and Standard Webhooks senders are supported.

status-webhooks.md: status.openbot.run feed.xml; a notify job runs about 5 minutes after an event; subscriptions live in the STATUS_WEBHOOKS secret (id, url, secret of at least 32, format json|slack|discord, events, paused); events are incident.*, maintenance.*, service.changed and test; JSON payload version 1; headers x-openbot-event, x-openbot-delivery-id, x-openbot-timestamp and x-openbot-signature (HMAC-SHA256 of timestamp.delivery.body); a 2xx within 10 s succeeds, otherwise retries run from 5 to 320 minutes up to 8 tries (about 11 h).

## Sync and Team API

sync.md: sync-v1 keeps the host as source of truth; collections are keyed rows ([key,version]) and logs are cursor-based; names are <base>.v<N>; SYNC_LIMITS are 1,000 entries per 192 KiB chunk, 50,000 keys and 200 rows per page; the host side is src/main/team-api/sync-hub.ts and the client is packages/team-client/src/sync-client.ts; the message-log cursor comes from the sync_message_changes sequence; the support window is 60 days.

team-api.md: the host HTTP/WebRTC API with routes for conversations, messages, files, sync, auth ticket and capabilities.

change-rules.md: rules for changing shared contracts, migrations and compatibility.

## Skills plugins and computer use

Skills and plugins: discovery, install and admin (skills-and-plugins.md). Plugin distribution (plugin-distribution.md) covers plugin and skill distribution, marketplace publishing, admin tokens and signed installs.

Computer use (computer-use.md): cua-driver, screenshots, the accessibility tree, input and permissions.

Browser integration (browser.md): extension, tabs, CDP and browser-view streaming.

TROUBLESHOOTING notes for computer use: it needs cua-driver (macOS Screen Recording and Accessibility, Linux AT-SPI, CUA_DRIVER_RS_ENABLE_WAYLAND=1).

## Security and permissions

Electron security posture is contextIsolation and sandbox in the main process (main-process-design-notes.md).

Web client security: cookie-only auth plus X-OpenBot-Browser header, short Signal ticket, and HTML preview sandbox allow-scripts with never allow-same-origin (web-client.md).

Webhook signing: HMAC of timestamp.deliveryId.body with a whsec_ secret (webhooks.md). Status webhooks use HMAC-SHA256 of timestamp.delivery.body (status-webhooks.md).

Docker (docker.md): the image needs seccomp.json for the Electron sandbox and runs as a non-root user, with volumes and a health check; the image is also what hosted servers and Umbrel run.

Umbrel (umbrel.md): seccomp.json plus no-new-privileges.

Self-hosted server (self-hosted-server.md): control socket /run/openbot/control.sock (0700/0600, 4 KiB bodies).

Self-hosting keys (self-hosting.md): REMOTE_TICKET_KEY_ID, PRIVATE_JWK and PUBLIC_JWKS (ES256 P-256), REMOTE_AUTH_WEBHOOK_SECRET, SKILLS_ADMIN_TOKEN, SITE_REPORT_HASH_SECRET, REMOTE_SESSION_SECRET and TURN_SHARED_SECRET.

TROUBLESHOOTING: on Linux the AppImage needs an AppArmor profile and fusermount3 (never --no-sandbox); firewall should allow api.openbot.run, signal.openbot.run, openbot.run, *.openbot.run, github.com and *.githubusercontent.com over HTTPS 443 plus WebSocket and WebRTC UDP/TCP.

## Confidence and open questions

Confidence (from the digest): High for RELEASING, remote-session-deployment, self-hosted-server, self-hosting, status-webhooks, TROUBLESHOOTING, ui-foundation, umbrel, web-client, webhooks, sync and package.json; Medium for the remaining docs (summarized from full reads, detail compressed).

Unresolved: exact per-doc details of some architecture docs (watch-relay, integrations, analytics, account-live) were compressed; no doc was skipped.

UI details: tokens live in packages/brand/src/tokens.css (packages/brand/src/tokens.css), apps import from @openbot/ui only, and check:ui enforces zero budgets (ui-foundation.md). The compact control scale is 24/28/32/36 px, dark is default and light uses [data-openbot-color-scheme="light"].

Releases (RELEASING.md): GitHub Releases plus electron-updater; macOS Developer ID signing, notarization and staple; Windows Azure Artifact Signing (synthetifyartifactsign, profile SYNTHETIFY); Linux unsigned AppImages; release.yml on an annotated vX.Y.Z tag verifies tag equals package.json, runs an offline check and builds ARM64 plus x64 mac artifacts, Windows NSIS and Linux x64 plus arm64 AppImages, with SPDX SBOMs and provenance, one GitHub Release, and a stagingPercentage default of 10; Docker images go to ghcr.io with attestation; size caps are 700 MiB for update, NSIS and AppImage and 750 MiB for DMG; CHANGELOG.md plus changelog.d/<branch>.md fragments; mobile changelog.d and MOBILE_LATEST_VERSIONS.

Deployment notes: aws-ecs.md covers deploying the hosted server container on AWS ECS (task definition, env, health checks, logs). hosted-servers.md covers managed servers on openbot.run via the Account API plus Cloudflare (plans and storage, v2/hosting endpoints for plans, wake, restart, status, lifecycle and checkout, server snapshot template, claims). multi-tenant-hosting.md covers one Account API Worker fronting many servers with per-host Durable Object state, R2 per tenant, container isolation and routing. account-live.md covers the Account API live service (apps/auth-api) with D1 schema, R2 buckets, email-code auth, sessions, browser sessions, billing and live updates. analytics.md covers OpenPanel analytics (event names, opt-out, privacy). integrations.md covers integrations (GitHub App, OAuth, external apps). watch-relay.md covers the relay service for the watch companion and Live Activity updates.

Remote sessions (remote-session-deployment.md): Signal/TURN deployment with signal1 (sui-alexandria 95.216.243.233, home a) and signal2 (65.109.88.58, home b), ports 443/tcp, 3478/tcp+udp, 5349/tcp and relay 16384-65535/udp; regional homes us/au/sg selected within 1000 km; homes a and b in REMOTE_SIGNAL_HOMES; /admin/go-away with REMOTE_ADMIN_TOKEN; 20 s host failover; D1 migrations including 0044_remote_signal_homes.sql and 0087_ingress_signal_home.sql. signal-restart.md covers Signal restart and failover behavior (go-away, homes).

Self-hosted server: curl install-server.sh | sudo bash, then sudo openbot login, a one-time claim (15 min, 20 claims per 15 min), commands status/login/mobile-connect/name/logs/start/stop/restart/update/uninstall/version, Xvfb 1280x800 default display (OPENBOT_DISPLAY_SIZE 640x480 to 2576x2576), memory guards by turn count (2 gives 5 GiB or less, 8 gives 10 GiB or less, 16 and above more), max 100 agents, and it keeps /srv/openbot-hosted and /srv/openbot-keyring on uninstall.

Self-hosting needs Cloudflare Workers, D1 and R2 plus a domain, a Linux server with a static IPv4 and SMTP 465; accounts are separate and join links use openbot://join; deploy scripts/deploy-auth-api.ts via dotenvx; health at /health/live and /.well-known/jwks.json; hosted servers, the GitHub App, Slack, Telegram bot and Live Activity relay stay off; the app is started with OPENBOT_AUTH_API_URL and OPENBOT_REMOTE_SIGNAL_URL.

Umbrel: community store github.com/nightly-labs/openbot-umbrel-store (not official yet), a Docker image on Umbrel, a data folder per app id, a setup page on OPENBOT_SETUP_PAGE_PORT (8080; app on 4180) only when /opt/OpenBot/hosted/mode is container, updates via app store digest pin, build with bun scripts/umbrel-app.ts --version <x.y.z>, tested on umbrelOS 2.0.2.

Development checks (development-checks.md): Bun check/typecheck/lint/test gates, file-size budgets, check:ui and targeted test commands.

TROUBLESHOOTING extras: CLI setup (codex login, OPENBOT_CODEX_PATH, OPENBOT_CLAUDE_PATH); remote desktop is Linux x64 X11 only; voice runtime needs glibc 2.32+ on x64 and 2.17+ on arm64; GPU crash fallback via gpu-crash.json/gpu-start.json and OPENBOT_DISABLE_GPU; do not reset chat data on a missing chat (restart first); reset dirs are ~/.config/OpenBot (%APPDATA%\OpenBot) and ~/OpenBot.

Not verified: exact internal module boundaries, the preload API surface, and the detailed runtime of watch-relay, integrations, analytics and account-live beyond the digest lines above.

Source: OpenBot docs digest, task t-mxeymdud-5624.
