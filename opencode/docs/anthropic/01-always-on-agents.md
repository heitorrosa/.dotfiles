# Always-on agents (Anthropic, 2026-11-13)

Digest of "Building always-on agents" by William Hu, published 2026-11-13 at
https://claude.com/resources/articles/building-always-on-agents.

## Premise and the run cycle

Always-on agents are stateful and proactive. They manage context across
sessions, and they act without direct supervision.

They are not literally always on. Each stretch of work is a run.

A run has a simple shape:

- an event arrives
- a session runs the agent loop, where the session is the transcript of
  messages and tool calls
- the run writes back to stored state
- the agent sleeps

Five primitives surround the loop: event inbox, timers, memory, permissions,
and outbox.

The mental model matters because nothing here is a permanently running
process. The agent is idle between runs, and every run is driven by an event
that was durably recorded first.

## Event inbox

Event sources include webhooks, schedules, and background jobs.

Sources write events to a durable list, typically a database table. They do
this through a handler, typically an HTTP endpoint. A worker then reads
pending events from the inbox.

Two bookkeeping details are essential from the start:

- track status per event
- deduplicate on unique ids supplied by the source

Start with one inbox per user. That keeps ownership and ordering simple.

Best practices for the inbox:

- The handler should acknowledge quickly. Webhook providers treat slow
  responses as failures.
- Deep checks, such as prompt-injection screening, happen during the run,
  not in the handler.
- The inbox is the source of truth. If a worker dies, it can be replaced and
  retry the same event.
- Only one active worker per inbox. When an event arrives mid-run you must
  choose: push it to the next run, fold it into the current run, or interrupt
  and restart.
- Batch pending events, so several user messages become one run and one
  reply.

Not every event is equal. Continuation events, such as a user reply, resume
the existing session. Everything else starts a new session.

## Timers

There are two kinds of timers:

- follow-ups, a deadline the agent sets for itself
- schedules, a recurring cadence set by the user

Timers live in their own durable table, separate from the inbox. The inbox
holds only ready events.

A scheduler polls at a fixed interval. When it finds due timers it does three
things: marks a follow-up done or advances a schedule to its next occurrence,
appends an event to the inbox, and wakes the worker.

You can build the scheduler yourself, or use a durable execution engine.

## Memory

Runs are disjoint, so memory is what gives continuity across them.

Memory needs its own store, a directory of files on durable storage, usually
a database or object store. That store outlives the worker.

Rule of thumb: store only what the agent cannot look up again. For anything
already in another system, keep a pointer instead of a copy.

Four kinds of memory:

- User instructions: loaded on every run.
- User notes: what the agent learned about the user, such as role,
  preferences, and corrections. Start with one file. Later, use several small
  files with only an index loaded.
- Past messages: what the agent already told the user, so it does not repeat
  itself.
- Task progress: what is done and what is left for each ongoing task, so a
  new run can resume.

Dreaming can curate memories across sessions.

Inside the context window, the system prompt, tool definitions, and memory
files are overhead on every run. Keep them lean and use prompt caching.

Compaction or a fresh session both lose detail, so persist what must survive.

## Permissions

Permissions are the highest risk area, because a run holds the user's access
and is unattended.

Three mechanisms help:

- Credential store. Prefer a proxy outside the agent environment that
  injects credentials into outgoing requests.
- Auto mode. Classifiers review higher-risk actions and block dangerous
  ones. User review is still needed for the most important decisions.
- Deferred tool calls. A hook defers a call. The run ends with the session
  saved mid-call. The request is shown to the user, and the answer returns as
  an inbox event that starts a new run resuming the session. Meanwhile the
  worker can process other events.

## Outbox

Background agents deliver the outcome, not the stream.

A run ends in one of three ways: sending a message, deciding nothing is
needed, or deferring for input.

A formal outbox, a table plus a dispatcher, is needed only to pace messages
or recover from errors. Most agents just need a send tool.

Tune volume with evals. Start quiet, then earn attention.

## Putting it together

The full cycle:

- an event arrives
- a run starts
- memory is read and updated
- the outbox sends the outcome
- the user replies, which is a new event
- timers wake later runs

Claude Managed Agents provide schedules, memory, permissions, and the
session and run. Follow-up timers, the inbox, and the outbox are what you
build.

## What this means for our setup

- The board is our inbox and outbox of tasks: tasks are durable records,
  workers read them, and results are posted back.
- board_digest and the plugin's idle events are our worker wake: an idle
  worker is nudged when there is work to pick up.
- The automation tool is our timers: it schedules prompts and actions to run
  later or on a cadence.
- memo is our memory: skills, notes, and saved context persist across
  sessions.
- Permission config plus the board gates are our permissions: actions are
  constrained by configuration and by the board's control points.
- Board posts are our outbox: the outcome is delivered as a message rather
  than as the stream of work.
