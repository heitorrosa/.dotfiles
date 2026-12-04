import { createSignal } from "solid-js"

export type ChannelMember = {
  member_id: string
  label: string
  kind: string
  last_seen_ms?: number
}
export type Message = {
  id: string
  seq: number
  from: string
  author: string
  text: string
  at: string
  ts?: number
  client_key?: string
}
export type Channel = {
  id: string
  name: string
  archived: boolean
  seq: number
  unread: number
  last_read_seq: number
  members: ChannelMember[]
}
export type ChannelsSnapshot = { channels: Channel[]; messages: Record<string, Message[]> }

// Main-process bridge. Every call reads/writes the channels files; no agent seat is
// ever touched. `post` writes an outbox file, `markRead` writes a read record to the
// outbox-read directory, `changed` cheaply probes index.json before a delta snapshot.
export type ChannelsApi = {
  snapshot(since?: Record<string, number>): Promise<unknown>
  changed?(): Promise<unknown>
  post(input: { channel_id: string; text: string; key: string; mentions?: string[] }): Promise<unknown>
  markRead(input: { channel_id: string }): Promise<unknown>
}

const [channels, setChannels] = createSignal<Channel[]>([])
const [messages, setMessages] = createSignal<Record<string, Message[]>>({})
// Optimistic rows keyed by channel; removed once the server row with the same client_key arrives.
const [pending, setPending] = createSignal<Record<string, Message[]>>({})
const [activeId, setActiveId] = createSignal("")
const [viewOpen, setViewOpen] = createSignal(false)
const marked = new Map<string, number>()
// Last seen seq per channel, sent as the delta cursor.
const cursors = new Map<string, number>()

let api: ChannelsApi | null = null

const PROBE_MS = 300
const FALLBACK_MS = 2000

// The probe interval lives on the window so a hot-reloaded module instance can clear the
// previous instance's interval instead of leaving it running alongside its own.
type TimerWindow = Window & { __channelsTimer?: ReturnType<typeof setInterval> }
const timerWindow = (): TimerWindow | null =>
  typeof window === "undefined" ? null : (window as TimerWindow)

const at = (ts: number): string =>
  new Date(ts || Date.now()).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })

const normalize = (raw: unknown): ChannelsSnapshot => {
  const snap = raw as { channels?: unknown; messages?: unknown } | null
  const list = Array.isArray(snap?.channels) ? snap!.channels : []
  const out: Channel[] = []
  for (const c of list as Array<Record<string, unknown>>) {
    const id = String(c.id ?? "")
    if (!id) continue
    out.push({
      id,
      name: String(c.name ?? id),
      archived: !!c.archived,
      seq: Number(c.seq) || 0,
      unread: Number(c.unread) || 0,
      last_read_seq: Number(c.last_read_seq) || 0,
      members: Array.isArray(c.members) ? (c.members as ChannelMember[]) : [],
    })
  }
  const rawMsgs = (snap?.messages ?? {}) as Record<string, unknown>
  const msgOut: Record<string, Message[]> = {}
  for (const channel of out) {
    const rows = Array.isArray(rawMsgs[channel.id]) ? (rawMsgs[channel.id] as Array<Record<string, unknown>>) : []
    msgOut[channel.id] = rows.map((m) => {
      const ts = Number(m.ts) || 0
      const key = String(m.client_key ?? "")
      return {
        id: String(m.id ?? ""),
        seq: Number(m.seq) || 0,
        from: String(m.from ?? ""),
        author: String(m.author ?? m.from ?? ""),
        text: String(m.text ?? ""),
        at: at(ts),
        ts,
        ...(key ? { client_key: key } : {}),
      }
    })
  }
  return { channels: out, messages: msgOut }
}

const same = (a: unknown, b: unknown): boolean => {
  try {
    return JSON.stringify(a) === JSON.stringify(b)
  } catch {
    return false
  }
}

// Reuse existing rows for unchanged messages so <For> does not rebuild them (full snapshot).
const reuseRows = (prev: Message[] | undefined, next: Message[]): Message[] => {
  if (!prev?.length) return next
  const byId = new Map(prev.map((m) => [m.id, m]))
  return next.map((m) => {
    const p = byId.get(m.id)
    return p && same(p, m) ? p : m
  })
}

// Delta rows are only new ones (seq > cursor); keep the old objects and append.
const mergeRows = (prev: Message[], next: Message[]): Message[] => {
  const ids = new Set(prev.map((m) => m.id))
  const out = prev.slice()
  for (const m of next) {
    if (ids.has(m.id)) continue
    out.push(m)
    ids.add(m.id)
  }
  return out
}

// After a successful apply: a server row carrying a client_key replaces the matching
// pending row (same key), and any pending row older than the earliest received row is
// stale and dropped. Runs on every apply, not only when keys are present.
const reconcile = (snap: ChannelsSnapshot) => {
  const cur = pending()
  if (!Object.keys(cur).length) return
  let changed = false
  const next: Record<string, Message[]> = {}
  for (const [id, rows] of Object.entries(cur)) {
    const received = snap.messages[id] ?? []
    const seen = new Set<string>()
    let earliest = 0
    for (const m of received) {
      if (m.client_key) seen.add(m.client_key)
      if (m.ts && (!earliest || m.ts < earliest)) earliest = m.ts
    }
    const kept = rows.filter((m) => {
      if (m.client_key && seen.has(m.client_key)) return false
      if (earliest && m.ts !== undefined && m.ts < earliest) return false
      return true
    })
    if (kept.length !== rows.length) changed = true
    next[id] = kept
  }
  if (changed) setPending(next)
}

const apply = (snap: ChannelsSnapshot, full: boolean) => {
  if (full) {
    const prev = channels()
    const byId = new Map(prev.map((c) => [c.id, c]))
    setChannels(snap.channels.map((c) => {
      const p = byId.get(c.id)
      return p && same(p, c) ? p : c
    }))
    const next: Record<string, Message[]> = {}
    for (const ch of snap.channels) next[ch.id] = reuseRows(messages()[ch.id], snap.messages[ch.id] ?? [])
    setMessages(next)
    cursors.clear()
    for (const ch of snap.channels) cursors.set(ch.id, ch.seq)
  } else {
    const prevChannels = channels()
    const byId = new Map(prevChannels.map((c) => [c.id, c]))
    for (const c of snap.channels) {
      const p = byId.get(c.id)
      byId.set(c.id, p && same(p, c) ? p : c)
    }
    // Keep the snapshot's channel order, appending any channel seen only before.
    const ordered = snap.channels.map((c) => byId.get(c.id)!)
    const present = new Set(snap.channels.map((c) => c.id))
    for (const c of prevChannels) if (!present.has(c.id)) ordered.push(c)
    setChannels(ordered)

    const prevMsgs = messages()
    const nextMsgs = { ...prevMsgs }
    for (const [id, rows] of Object.entries(snap.messages)) {
      nextMsgs[id] = mergeRows(prevMsgs[id] ?? [], rows)
    }
    setMessages(nextMsgs)
    for (const c of snap.channels) cursors.set(c.id, c.seq)
  }
  reconcile(snap)
  if (!channels().some((c) => c.id === activeId())) setActiveId(channels()[0]?.id ?? "")
}

export const refreshChannels = async (full = false): Promise<void> => {
  if (!api) return
  try {
    const since = full ? undefined : Object.fromEntries(cursors)
    apply(normalize(await api.snapshot(since)), full)
  } catch {
    // main process unreachable: keep the last snapshot
  }
}

// Starts the change probe. Returns a disposer for onCleanup.
export const configureChannels = (bridge: ChannelsApi): (() => void) => {
  api = bridge
  void refreshChannels(true)
  const probe = bridge.changed?.bind(bridge)
  const host = timerWindow()
  if (host?.__channelsTimer) clearInterval(host.__channelsTimer)
  const timer = probe
    ? setInterval(() => {
        void (async () => {
          try {
            const res = (await probe()) as { changed?: boolean } | null
            if (!res || res.changed) await refreshChannels()
          } catch {
            // probe failure: try again next tick
          }
        })()
      }, PROBE_MS)
    : setInterval(() => void refreshChannels(), FALLBACK_MS)
  if (host) host.__channelsTimer = timer
  return () => {
    clearInterval(timer)
    if (host && host.__channelsTimer === timer) host.__channelsTimer = undefined
    api = null
  }
}

export const channelList = (): Channel[] => channels()
export const getChannel = (id: string): Channel | undefined => channels().find((c) => c.id === id)
// Channel names are stored bare; every surface shows the existing "# name" look.
export const channelLabel = (channel: Channel | undefined): string => {
  if (!channel) return "# channels"
  return channel.name.startsWith("#") ? channel.name : `# ${channel.name}`
}
// Synced rows render strictly by seq; pending rows (no seq) go last in send order.
// Rows with no text are never rendered (blank bubbles) but stay in the data.
export const channelMessages = (id: string): Message[] => {
  const nonEmpty = (m: Message) => m.text.trim().length > 0
  const synced = (messages()[id] ?? []).filter(nonEmpty).sort((a, b) => a.seq - b.seq)
  const extra = (pending()[id] ?? []).filter(nonEmpty)
  return extra.length ? [...synced, ...extra] : synced
}

export const activeChannel = (): string => activeId()
export const setActiveChannel = (id: string): void => {
  setActiveId(id)
  markChannelRead(id)
}

export const channelsViewOpen = (): boolean => viewOpen()
export const openChannelsView = (): void => setViewOpen(true)
export const closeChannelsView = (): void => setViewOpen(false)

// Writes a read record to the outbox; the server moves only the "user" cursor. The
// local unread clears at once so the badge does not wait for the probe.
export const markChannelRead = (id: string): void => {
  const channel = getChannel(id)
  if (!channel || !api) return
  if ((marked.get(id) ?? 0) >= channel.seq && channel.unread === 0) return
  marked.set(id, channel.seq)
  if (channel.unread !== 0) {
    setChannels(channels().map((c) => (c.id === id ? { ...c, unread: 0, last_read_seq: c.seq } : c)))
  }
  void api.markRead({ channel_id: id }).catch(() => marked.delete(id))
}

export const openChannel = (id: string): void => {
  setActiveChannel(id)
  openChannelsView()
}

const addPending = (channelId: string, row: Message) => {
  setPending({ ...pending(), [channelId]: [...(pending()[channelId] ?? []), row] })
}

const dropPending = (key: string) => {
  const cur = pending()
  let changed = false
  const next: Record<string, Message[]> = {}
  for (const [id, rows] of Object.entries(cur)) {
    const kept = rows.filter((m) => m.client_key !== key)
    if (kept.length !== rows.length) changed = true
    next[id] = kept
  }
  if (changed) setPending(next)
}

// Writes one outbox file; the server's poller posts it and deletes the file. The row
// shows at once and is reconciled by client_key when the server row arrives.
export const sendMessage = async (text: string, mentions?: string[]): Promise<boolean> => {
  const trimmed = text.trim()
  if (!trimmed || !api) return false
  const channel_id = activeId()
  if (!channel_id) return false
  const key =
    globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`
  addPending(channel_id, {
    id: `pending:${key}`,
    seq: Number.MAX_SAFE_INTEGER,
    from: "user",
    author: "you",
    text: trimmed,
    at: at(Date.now()),
    ts: Date.now(),
    client_key: key,
  })
  try {
    await api.post({ channel_id, text: trimmed, key, mentions })
    return true
  } catch {
    dropPending(key)
    return false
  }
}
