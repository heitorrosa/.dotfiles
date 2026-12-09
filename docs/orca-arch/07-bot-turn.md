# 07 Bot turn and federation transport

## Overview

This document covers the runtime path of one bot turn, from intake to a settled outcome, and the federation transport that carries peer mail between servers.
The orchestration database schema is documented in 06-orchestration.md; this doc is only the runtime turn and transport path.
All paths are under the Orca repo root, read from stablyai/orca@main.
The main-process wiring lives in src/main/runtime/orca-runtime-bots.ts, but that file is runtime wiring, not the per-turn loop.
The actual turn runs through bot-chat-session.ts, bot-chat-delivery.ts, send-agent-turn.ts and bot-run-turn-watch.ts.

## Wiring entry

- orca-runtime-bots.ts constructs BotController (src/main/runtime/orca-runtime-bots.ts:76-124).
- It owns the single BotsDbWorkerClient (:202).
- It owns botWork (:205) and botItems (:212).
- It installs the botSessions hooks (:154-167).

## One bot turn end to end

1. Session resolution and intake lock: deliverUnderLock holds a key only through admission. The key is homeLockKey(botId, of) for the Home path and sessionLockKey(botId, root) for a chat: src/main/bots/bot-chat-session.ts:161-178, :194-195, :207-208.
2. Admission: the admitting host wraps host.send and resolves admission when the send starts: bot-chat-session.ts:172-173.
3. Prompt assembly: createBotTurnContext builds the turn context: src/main/bots/bot-turn-context.ts:55-82.
4. Session instructions, first-run rules and mentions come from bot-structured-session-wiring.ts:24-31.
5. The person-side messages of the turn are read from the journal by turnMessages: bot-turn-messages.ts:33-69.
6. Dispatch and send: deliver(...) (bot-chat-delivery.ts, imported at bot-chat-session.ts:27-31) sends through StructuredAgentTurnHost.send (src/main/runtime/orchestration/turn-delivery/send-agent-turn.ts).
7. The structured session is created by createStructuredAgentSessionForWorktree (bot-chat-session.ts:275) or createBackgroundStructuredAgentSession (:274) inside startBotSession (:244).
8. Turn watch: watchBotTurnEnds (bot-run-turn-watch.ts:182) subscribes to turn completions and to the session stream; see Turn watch internals.
9. Settlement: the turn end flows into bot request outcomes and dispatch ownership; see Settlement and dispatch ownership.

## Turn watch internals

watchBotTurnEnds (bot-run-turn-watch.ts:182) subscribes to turn completions (:189-204) and to the session stream (:227-251).
readRunTurn (:75-135) places the send on its turn with structuredAgentSessionSendTurn (:84).
It returns null while running (:114-116), keeps waiting if the turn stopped on a question (:118-120), and returns outcome/message/error at the end (:128-134).
Journal changes are coalesced (:221-224).
Output-only batches are filtered by batchChangesTurnEvidence (:158-177).

## Settlement and dispatch ownership

Turn-end flows through BotSessionHooks / bot-turn-ended.ts into bot request outcomes.
BotDispatchPlacement follows the bot's dispatches and the workers they started (bot-chat-dispatches.ts:21-124).
BotDispatchOwners maintains the dispatch to bot reverse index (bot-dispatch-owners.ts:25-62).
Worker completion settles through settleWorkerReport (lifecycle-reconciliation.ts:299-316).

## Relay transport

CloudRelayTransport implements RpcTransport, and MobileSocketTransport runs over a WebSocket to a relay cell (src/main/runtime/rpc/transports/relay-transport.ts:77-102).
createRelayDataSocket honors proxy env (:32-45).
Dial, upgrade headers and early E2EE attach are in relay-data-socket-opener.ts:20-33, 39-127.
TCP_NODELAY is set on open (:127-132).

## Routing and mutation receipts

OrchestrationDispatchRouting sends peer callers down compatibility/remote-owned forwarding, lazily imported (src/main/runtime/rpc/orchestration/orchestration-dispatch-routing.ts:30-68).
It wraps federation methods in a durable mutation receipt (:74-89).

## Peer mail pull loop

PeerMailRelay keeps one pull loop per paired server.
The server never dials back.
Each pull long-polls (PULL_WAIT_MS = 20_000, PULL_TIMEOUT_MS = 35_000), imports queued items, then acknowledges (src/main/runtime/orchestration/federation/peer-mail/peer-mail-relay.ts:37-63).
Conversations are home or peer (create-graph-tables-sql.ts:130-143).
Unacked items live in federation_relay_items (partial index acked_at IS NULL, :109-111).

## Federation cadence

FederationRelayScheduler runs one self-rescheduling sync per dispatch at about 30 s base with exponential failure backoff (federation/relay/federation-relay-scheduler.ts:7-18).

## Pairing, E2EE and relay transport

Pairing
- Ticket mint: device-credential.ts:14-38 (ticket:true :33; tokenHash=sha256 :27; offerExpiresAt :36). The token is 24-byte hex (device-credential.ts:10).
- Exchange window: TICKET_EXCHANGE_WINDOW_MS=10*60_000 (pairing-ticket-exchange.ts:20), window check :23-27. Mobile offer TTL is 10 minutes (pairing-offer-expiry.ts:13), runtime offer 60 minutes (:14).
- Single use: planTicketExchange (pairing-ticket-exchange.ts:44-88); promoteExchangedTicket :91-111 sets credentialRevision+1 (:109); validateToken retires the ticket (device-registry.ts:247-250).
- Hashing and storage: sha256 (device-token-hash.ts:8-10), constant-time compare :16-19, plaintext stripped before disk :82-97.
- Revocation: removeDevice (device-registry.ts:166-168), removeDevices :170-178, durable prune :329-336. Relay revoke queue: mobile-pairing-offer-mint.ts:180-207.

E2EE v2
- Contract and ciphers: mobile-e2ee-v2-contract.ts:1-6; hello/ready :16-40; validation :54-107; transcript :110-153.
- Key exchange is X25519 via nacl.box.before (e2ee-crypto.ts:13-15). The HKDF-SHA256 schedule (mobile-e2ee-v2-node-key-schedule.ts:13-32) produces the mobile-to-desktop key, the desktop-to-mobile key and a 96-byte sessionId.
- Direction keys: mobile-e2ee-v2-desktop-session.ts:45-46; open mobile-to-desktop :130, seal desktop-to-mobile :147.
- Counters are bigint inbound/outbound (:39-40), post-increment (:139, :155). The nonce is a 12-byte sessionId prefix plus direction, kind and a 64-bit counter (framing.ts:148-162). The AES-GCM IV is :165-177 and the header is 42 bytes (:36). FRAME_VERSION=2 (framing.ts:148-162, where the nonce carries v=2).
- e2ee_ready is plaintext before auth (e2ee-channel.ts:241-242); after ready all text and control is sealed (:322-326). Relay connections require v2 (mobile-socket-wiring.ts:227).
- Early attach from the hello header: mobile-e2ee-early-session.ts:10-52; relay-data-socket-opener.ts:21-31.

Relay transport
- Dial: relay-transport.ts:178-221 (URL :201); proxy env createRelayDataSocket :26-36, env-proxy-websocket-agent.ts:15-16, :137-140, :307-326.
- Upgrade headers: relay-data-socket-opener.ts:15-31; header names mobile-relay-phone-protocol.ts:11-16.
- Early attach :80-87; first-frame fallback :102-113. TCP_NODELAY is set at :125 and :160-171; the server side is ws-transport.ts:252.
- Framing: relay-frame-decoder.ts:9-13 (13-byte header, 16 MiB max payload), fields :144-149 (type/id/ack/payload); the length is readUInt32BE(9) :120.
- Heartbeat is 15 s (ws-transport.ts:41-42); 3 missed probes (remote-runtime-server-heartbeat.ts:5, 20-22, 63-105).
- Caps: 128 WebSockets (ws-transport.ts:35), 256 TCP descriptors (:37, :242), reject :276-277.

## Bot-request intake and wake

- sendBotRequest (src/main/runtime/rpc/methods/orchestration/messaging/bot-request-send.ts:105-114) calls admitBotRequestMail (:116+).
- check() (:125-142) applies botRequestRefusal, then sendKey (:180-188).
- A dedupe pre-check via db.botRequestBlocked runs at :204-207.
- admit() (:218-269) inserts the mail and row inside SAVEPOINT bot_request_admission; a new chat is reserved at :271-280.
- The card is written at :257.
- The wake is runtime.notifyMessageArrived(to_handle, type) inside recordReceiptForPostCommitNudge at :258-262; the nudge is held or sent at :263-267.
- The receiver reads listUnreadBotRequests and records an outcome of answered, posted, unanswered or dropped (bot-request-outcomes.ts). The open index removes the row when it is read.
- bot_requests fields are message_id, root_key, from_bot_id, to_bot_id, purpose, depth, record, created_at and send_key (bot-request-store.ts:9-23); taken_by and awaiting are added in migrate-v50.ts:5,9.
- Indexes: idx_bot_requests_pair (bot-request-store.ts:21-22), idx_bot_requests_send (migrate-v48.ts:30), idx_bot_requests_awaiting on taken_by WHERE awaiting=1 (migrate-v50.ts:42-43) and idx_bot_requests_to_bot (orchestration-db.ts:225-226).
- Dedupe matches the same send_key with no outcome and ignores status (bot-request-store.ts:96-115).
- open_bot_requests is keyed by (from_handle, message_id) (bot-request-open-index.ts:40).

## Confidence and open questions

- Turn watch, send/delivery and dispatch ownership: High (read directly).
- Relay transport framing and peer-mail pull loop: High.
- Intake to prompt-assembly ordering: Medium.
- E2EE handshake internals (mobile-socket-wiring) and the rpc/methods structured-session create bodies were not read.
- Pairing, E2EE and relay transport: High for the cited files, Medium for the unlisted integration points.
- Exact v field values inside the hello/ready objects were not read (mobile-e2ee-v2-contract.ts:16-40 shows only field names).
- Not verified: relay control-plane (phone hello/relay-moved) framing beyond the data socket, the renderer web/packages client variant, the mobile-socket-device-key flow and the exact pairing RPC route minting tickets.

Source research task: t-mxevs60t-b1a0 plus t-mxeymdyv-dbb7 plus t-mxez5orp-a307.
