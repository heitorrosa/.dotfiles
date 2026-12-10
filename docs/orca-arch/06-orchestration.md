# 06 Orchestration database and coordination

## Overview

This document describes the Orca orchestration database, the coordination machinery around it, and the paths that drive a turn from message arrival to settlement.

Source: stablyai/orca@main, read-only research. All paths are under the Orca repo root. The repo was read at github.com/stablyai/orca main (tree 282c74ca) via raw.githubusercontent.com and api.github.com.

Status: Partial. Schema, lifecycle, federation relay and group-room plumbing were verified against source. The full per-turn bot orchestration entry file was not read.

Confidence: schema, lifecycle, federation relay and groups are High. Bot-turn sequencing is Medium.

Where the source material is silent on a point, this document says "Not verified" rather than guessing.

## Schema tables core DB

Core DB file: src/main/runtime/orchestration/db/schema/create-core-tables-sql.ts

- runs (id PK, objective, home_database, coordinator_handle, coordinator_pane_key, coordinator_orca_session_id, coordinator_orca_session_id_generation, consumer_generation, legacy)
- messages (id, run_id, delivery_contract CHECK legacy_direct|current_delivery|audit_only, from_handle, to_handle, type CHECK status|dispatch|worker_done|merge_ready|escalation|handoff|decision_gate|question|heartbeat, priority CHECK normal|high|urgent, thread_id, payload, read, sequence PK AUTOINCREMENT, delivered_at, sender_pane_key, pointer_enter_pending, pointer_pty_id, pointer_process_incarnation); indexes idx_inbox(to_handle,read), idx_thread(thread_id)
- run_coordinator_handles (run_id, terminal_handle) plus triggers that remember and forget the coordinator
- deliveries (run_id, mailbox_handle, consumer_generation, message_ids, status CHECK outstanding|acknowledged|fenced)
- mutation_receipts (caller_fingerprint, request_id, method, payload_hash, state CHECK pending|completed, receipt) PK(caller_fingerprint,request_id); mutation_caller_identities (transport PK, caller_fingerprint UNIQUE)
- worker_dispatches (dispatch_id PK, runtime_epoch, state CHECK starting|ready|start_unknown|failed|succeeded|stopping|stop_unknown|stopped|abandoned, stage, worktree_id, agent_terminal_handle, setup_state, effects, residual_resources)
- worker_terminal_resources (origin_dispatch_id, owner_dispatch_id, prior_owner_dispatch_ids, terminal_handle, pane_key, process_incarnation, endpoint_id, host_scope, ownership_state CHECK owned|transferred|user_owned|external|released, release_state CHECK not_requested|retained|requested|releasing|released|unknown, auto_release_at, resume_session); unique on owner_dispatch_id
- attempt_observation_facts, structured_pointer_operations, structured_mail_sends, worker_terminal_archives, orchestration_maintenance

Schema is versioned with PRAGMA user_version. Migrations run from v2 to v55 (schema/migrate.ts:37-82, migrate-v*.ts, SCHEMA_VERSION in contract-constants.ts).

## Schema tables graph DB

Graph DB file: .../schema/create-graph-tables-sql.ts (path abbreviated in the source material; it is the graph schema beside the core schema).

- tasks:157 (id, run_id, parent_id, created_by_terminal_handle/pane_key/process_incarnation/run_generation, task_title, display_name, spec, status CHECK pending|ready|dispatched|completed|failed|blocked, deps, result)
- dispatch_contexts:183 (id, run_id, task_id, contract_version, launch_token_hash, assignee_handle/pane_key/orca_session_id, capability_hash, process_incarnation, retry_of_dispatch_id, creator_dispatch_id, creator_handle/pane_key/orca_session_id, creator_turn_source, origin_ref, host_scope, status CHECK pending|dispatched|completed|failed|circuit_broken, failure_count, last_failure, termination_reason, depth, consumer_generation, dispatched_at, completed_at, last_heartbeat_at, progress_note, follow_up_of_dispatch_id, follow_up_mail_at, brief_fetched_at, brief_context)
- decision_gates:245 (id, run_id, task_id, question, options, status CHECK pending|resolved|timeout, resolution, resolved_at)
- coordinator_runs:265 (id, spec, status CHECK idle|running|completed|failed, coordinator_handle, poll_interval_ms DEFAULT 2000, scheduler_lost_at)
- federated_dispatches:31 (dispatch_id, environment_id/name, peer_fingerprint, remote_runtime_epoch, protocol_version, remote_worktree_id/terminal_handle, to_home_imported_sequence, to_home_acknowledged_sequence, home_auto_release_at/state)
- remote_dispatch_attachments:48 (home_run_id, dispatch_id, task_id, home_peer_fingerprint, runtime_epoch, capability_hash, pane_key, process_incarnation, state (same enum), stage, to_worker_imported_sequence, depth, consumer_generation)
- federation_relay_items:92 (dispatch_id, direction CHECK to_home|to_worker, sequence, message_id, kind, payload, byte_count, acked_at) PK(dispatch_id,direction,sequence), UNIQUE(dispatch_id,direction,message_id)
- remote_questions:113 (message_id PK, dispatch_id, status CHECK pending|answered|closed, answer_message_id, answer_body, answered_at)
- peer_mail_conversations:130 (conversation_id PK, role CHECK home|peer, environment_id, peer_fingerprint, local_party, local_pane_key); peer_mail_messages:146 (message_id PK, conversation_id, sender_label, remote_party)

## Remote-owned and paired asks

Remote-owned tables - .../remote-owned/remote-owned-schema-sql.ts:

- remote_run_links:11 (conversation_id PK, run_id, environment_id, peer/home_fingerprint, pairing_revision, peer_run_id, state CHECK open|cancel_owed|closed, cancel_key/attempt/retries, last_imported_sequence)
- remote_placements:38 (task_id PK, run_id, environment_id, conversation_id, state CHECK reserved|accepted, request_key, prior_task_status, dispatch_id, send_attempt, creator_*, asker_unproven)
- remote_dispatches:66 (dispatch_id PK, status, worker_state, stop_owed/count/attempt, task_settled_here 0/1/2, asker_proven, worktree_id)
- remote_stop_intents:112
- remote_owned_questions:120

Paired asks - .../db/federation/paired-server-asks-store.ts:15-65: paired_server_introductions, paired_server_allowances, paired_server_access, paired_server_asks, paired_server_announced, paired_server_access_migration.

Remote-owned tables change only from the server's queue in its order (remote-owned-schema-sql.ts:6-8).

## Group rooms

Group room tables - .../db/bot-groups/bot-group-store-db.ts:105-122: bot_groups, bot_group_messages, bot_group_operations, bot_group_pending, bot_group_worker_operations, bot_group_peer_mail_operations, bot_group_sidebar, bot_group_remote_asks(request_id PK, message_id), bot_group_remote_asks_scanned(id=1, sequence).

Related group room tables: bot_group_reply_intents (bot-group-reply-intents-db.ts:29), bot_group_posted_replies, bot_group_mail_reply_wakes(message_id UNIQUE, session_id), bot_group_reply_anchor_frontier (bot-group-posted-replies-db.ts:44,53,72).

Messages thread by json_extract(record,'$.threadId') (bot-group-messages-db.ts:87).

A remote ask is recorded when the message is appended: each remoteAsks[].requestId does INSERT OR IGNORE INTO bot_group_remote_asks(request_id,message_id) (:133-136). getBotGroupRemoteAskMessage maps a request to a message (:104-109).

Answers reconcile through listBotGroupRemoteAnswerMessages, joining messages on to_handle and thread_id (:257-271).

Ordering is reserved by bot_group_reply_intents (reserveBotGroupReplyIntent, storedBotGroupReplyOrder) with a posted-reply anchor frontier.

## Worker relation

- dispatch_contexts is the Task to Dispatch edge.
- worker_dispatches is keyed by dispatch_id.
- worker_terminal_resources joins owner_dispatch_id to terminal_handle with prior_owner_dispatch_ids.
- remote_dispatch_attachments mirrors a dispatch on the home side for a paired server.
- federated_dispatches binds it to an environment.
- BotDispatchOwners is an in-memory reverse index Map<dispatchId, Set<botId>> (src/main/bots/bot-dispatch-owners.ts:13), maintained by replace, forget and prune (25-62).

## Turn lifecycle trace

- Message arrives, a messages row is written, and a delivery row is written in deliveries (fenced by consumer_generation). The mailbox consumer routes it, then lifecycle reconciliation runs.
- lifecycle-reconciliation.ts:124-137: only worker_done and heartbeat are reconciled. All other message types return ignored.
- Heartbeat (:140-183): requires a dispatchId. The dispatch must exist and be dispatched, else it is suppressed (165-170). A pane authority check runs, else convertLifecycleMessageToRejection(msg.id,'sender_not_assignee',reason) (172-178). recordHeartbeat(dispatchId, created_at) updates only that dispatch, so stale heartbeats cannot mask a hung retry (180-181).
- worker_done (:185-317): validates taskId, dispatchId and outcome=succeeded|failed. It ignores a paired server's own worker (:240-242) and federated relay senders (:271-273). It rejects task_dispatch_mismatch (:262-270), checks authority (:274-279), then settleWorkerReport({taskId,dispatchId,outcome,result,observation}) (:299-305) returns failed or completed with autoReleaseAt (:309-316).
- State transitions are a single guarded UPDATE ... WHERE id=? AND state IN (allowed) with an explicit transition graph: lifecycle-transition.ts:67-70 (entity to table/status column), :75 LEGAL_TRANSITIONS, :107 settled dispatch states, :144-208 CAS plus lifecycle_conflict.

## Edits deletes unread and stalls

- Deletes are recorded in removed_orchestration_work (create-graph-tables-sql.ts:155,182; removed-orchestration-work-store.ts). Additive delete triggers purge attempt_observation_facts (:15-27).
- Rejected messages are marked via convertLifecycleMessageToRejection and lifecycle-rejection-marker.ts.
- Unread is the messages.read flag: listUnreadBotGroupRoomMail selects WHERE to_handle=? AND read=0 (bot-group-messages-db.ts:277-284), served by idx_inbox(to_handle,read).
- Stalls ride on dispatch_contexts.last_heartbeat_at plus the turn-stop watchers (chat-worker-stall, chat-worker-usage-limit-stall, worker-presence).

## Federation sync

FederationRelayScheduler (federation/relay/federation-relay-scheduler.ts) runs one self-rescheduling sync per dispatch:

- about 30 s base cadence (comment :7)
- FEDERATION_RELAY_WAIT_REARM_MS=15000 (:10)
- exponential failure backoff (:18)
- idle backoff
- keepAwake while a coordinator waits (:69-76)
- noteSynced resets cadence when mail moved (:92)

federation_relay_items stores only unacked mail (partial index acked_at IS NULL, create-graph-tables-sql.ts:109-111).

Peer mail: a home conversation pulls replies from environment_id over the pairing credential peer_fingerprint (:127-143). peer-mail-store.ts opens, lists and links messages.

Paired-server asks are pulled by a loop that names this computer and admits a batch after ack (paired-server-asks-loop.ts:6-38).

Remote-owned tables change only from the server's queue in its order (remote-owned-schema-sql.ts:6-8).

## Turns background runs gates and automations

- Turn watching: chatWorkerTurnStopReporter (chat-worker-turn-stops.ts:63). A turn held open by its own background tasks is a wait (:186-187). observeChatWorkerWorking releases a usage-limit stall (:298-307). An unbounded unknown turn still alerts rather than hiding a stall (:227).
- Background runs: WorkerBackgroundWaits records background-wait with fence background:<since> and wakes the chat after the background task exits (worker-background-waits.ts:47,190-195,257).
- Run and decision gates: decision_gates table. createGate checks the requester owns the Task's active Dispatch (decision-gate-store.ts:15-58) and refuses while a supervised Dispatch is active (:73-81). resolveGate, timeoutGate, listGates and getGate complete the API.
- Wake gates: mail-wake custody is kept in the orchestration DB, never on the sleep record (mailbox/routing/mail-wake-obligation.ts:11-12). mailWakeObligation and confirmsMailWake reconcile a retained attempt (:22-42). bot_group_mail_reply_wakes(message_id UNIQUE, session_id) wakes a group reply.
- Automations: coordinator_runs (poll 2000 ms) is the scheduler for coordinator loops, with scheduler_lost_at for loss detection. Automations surface through runtime/automation-saved-card.ts.

## Concurrency control

- dedupeInFlightRun (runtime/concurrency/in-flight-run-dedupe.ts:7-25): shares concurrent work by key, never caches settled results, and clears rejected runs without a late settlement evicting a newer one.
- Optimistic CAS in lifecycle transitions (WHERE state IN (allowed)).
- Idempotency: mutation_receipts keyed by (caller_fingerprint, request_id) with payload_hash.
- Fencing: deliveries.consumer_generation and dispatch_contexts.consumer_generation (bumped on re-point, create-graph-tables-sql.ts:220-222).
- dispatch-circuit-breaker with failure_count; one federation relay chain per dispatch.

## Confidence and open questions

Confidence: schema, lifecycle, federation relay and groups High; bot-turn sequencing Medium.

Open questions and unresolved items:

- The exact bot-turn orchestration entry (src/main/runtime/orca-runtime-bots.ts) and the per-turn bot loop were not read in that pass. They are covered in the companion doc 07-bot-turn.md from the follow-up read.
- Federation transport internals under src/main/runtime/rpc were not read (see 07-bot-turn.md).
- Details not stated in the verified material above are Not verified.

Source research task: t-mxevs60t-b1a0.
