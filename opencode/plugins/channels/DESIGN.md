# Channels plugin

Orchestrator chat plane, separate from the board. Board = work (tasks, headers,
gates). Channels = talk (rooms, messages, unread). A channel message never
creates a task, never passes a gate, never touches the board bind map.

Namespace is global. `CHANNELS_DIR` defaults to
`C:\Users\Administrator\.local\share\opencode\channels` and is overridable via
env `OPENCODE_CHANNELS_DIR`.

## Identity

A seat is `(channel_id, member_id)`. `member_id` is the OpenCode sessionID for
agents, the literal `"user"` for the human. `kind` is `"session"` or `"user"`.
One session may hold seats in many channels; one channel holds many sessions.

## Storage layout

- `index.json` — `{version:1, channels:{<id>:{id,name,created_by,created_at,archived,seq,members:{<member_id>:{member_id,label,kind,joined_at,last_read_seq,last_seen_ms}}}}}`.
  Atomic write (tmp + rename), only on membership/name/archive changes.
- `messages/<id>.jsonl` — append-only line
  `{id,channel_id,seq,from,author,text,ts,mentions:[member_id],reply_to:null|messageId}`.
  `from` is the member id (alias), `author` is the label snapshot at post time.
- `state/<id>.json` — `{seq}`, guarded by an in-process per-channel promise
  chain (no cross-process writer besides the server plugin).
- `outbox/<key>.json` — `{key,channel_id,from:"user",text,mentions:[],reply_to:null,ts}`.
  Server polls every 500 ms, posts idempotently, deletes the file.
- `outbox/.processed` — JSON array of recently processed keys (bounded), so a
  re-delivered file never double-posts across restarts.

## Module contract (frozen)

Each module owns only its files; the others are read-only.

### ids.js
- `newChannelId(now)` -> `"ch-<8hex>"`.
- `newMessageId(seq)` -> `"cm-<seq>-<6hex>"`.

### store.js
`createStore({dir, now=Date.now, log=()=>{}})` with async
`init/list/get/create/join/leave/addMember/removeMember/archive/post/read/markRead/touch`.

- `post()` increments `seq` under a per-channel lock and stamps `last_seen`.
- `read()` returns `{messages,hasMore,nextSeq}` and never mutates.
- `markRead()` clamps monotonic.
- Errors are `Error` with `.code` in
  `no_channel|no_member|already_member|not_owner`.

### wake.js
`createWake({ctx, log, floorMs=60000, now=Date.now})` -> `wake(targets, text)` ->
`Promise<string[]>`. Skips non-`"ses_"` ids, 60 s floor per session, prefers
`ctx.session.synthetic({sessionID,text})` else
`ctx.session.prompt({sessionID,text,delivery:"queue"})`, catches and logs.

### tools.js
`registerTools(editor, deps)` with `deps {store, wake, config, log}`. Eight tools
in order: `channel_list`, `channel_create`, `channel_join`, `channel_leave`,
`channel_invite`, `channel_kick`, `channel_post`, `channel_read`. All errors are
`{ok:false,error}` content, never thrown.

### outbox.js
`startOutbox({store, dir, log, intervalMs=500, now=Date.now})` -> `{stop(), tick()}`.
Reads `dir/*.json`, validates `from==="user"`, posts via `store`, idempotent by
key (durable across restarts via `outbox/.processed`), unlinks processed files.
Ticks are serialized so concurrent ticks never double-post. `stop()` clears the
interval timer.

### index.js
`Plugin.define({id:"channels", setup(ctx)})` wiring
config -> store -> wake -> `ctx.tool.transform(registerTools)` -> outbox, and
returns an idempotent disposer that stops the outbox timer.

## Tool list

1. `channel_list()` -> `{channels:[{id,name,archived,seq,unread,last_read_seq,members:[{member_id,label,kind,last_seen_ms}]}]}`,
   only channels where the caller holds a seat.
2. `channel_create({name, text?})` -> creator becomes owner and first member
   (cursor = seq); optional first message; returns `{id,seq}`.
3. `channel_join({channel_id, label?})` -> adds caller seat with
   `last_read_seq = channel.seq` (no backlog); `ok:false` if already a member,
   or `label_taken` if the (trimmed, case-insensitive) label is already used in
   the channel.
4. `channel_leave({channel_id})` -> removes caller seat.
5. `channel_invite({channel_id, member_id, label?})` -> owner only (`created_by`);
   same `label_taken` uniqueness rule as join.
6. `channel_kick({channel_id, member_id})` -> owner only; cannot kick self.
7. `channel_post({channel_id, text, mentions?, reply_to?})` -> member only.
   Each mention resolves to a member id and `mentions` stores only ids:
   `@all` (case-insensitive, all session members), a raw `member_id`,
   `@label` (case-insensitive unique label), or `@label#abcd` where `abcd` is
   the last 4 characters of the member id (case-insensitive), to disambiguate
   legacy duplicate labels. An ambiguous label returns
   `{ok:false,error:"ambiguous_mention",candidates:[{member_id,label}]}`;
   an unknown mention returns `{ok:false,error:"unknown_mention",candidates:[label]}`.
   `@all` wakes all session members except the author; returns
   `{ok,id,seq,woke:[member_id]}`.
8. `channel_read({channel_id, since?, limit?})` -> member only; default `since`
   = seat `last_read_seq`, limit 50 max 200; advances `last_read_seq` to the max
   seq returned (and to `channel.seq` when fully caught up); stamps
   `last_seen_ms`. Returns `{messages, has_more, next_seq, unread}`.

## Wake rules

Targets = mentioned seats (excluding author) + `reply_to` parent author only
when that author's `kind === "user"` (agent replies never wake agents) + `@all`
(all session members except author). 60 s floor per target session, in memory.
Aggregate all pending channels into one line:
`[channels] N unread: #name(2), #other(1). Use channel_read.` Deliver via
`ctx.session.synthetic` else `ctx.session.prompt({delivery:"queue"})`,
fire-and-forget with a catch. Never include message bodies.

## Rate limit

Per seat: 30 posts/min, burst 5, configurable in `config.json`; 0 disables.

## Cache rule

No prompt-prefix injection anywhere. Counts are derived
(`channel.seq - last_read_seq`) and returned only by tool calls. No hooks in
v1. Wakes are appended turn-boundary messages.

## GUI

The human is the `"user"` seat. The GUI reads the same files (poll every 2 s)
and never advances agent seats. It posts by writing outbox files; the active
session is not the poster.
