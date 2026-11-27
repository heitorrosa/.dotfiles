import { Panel, Plugin, Slot, type Context, type MountedSession, type PanelTab } from "@opencode/plugin/gui"
import { createEffect, createSignal, on, onCleanup, onMount, Show, type JSX } from "solid-js"
import { Portal } from "solid-js/web"
import { BoardPanel } from "./board-panel"
import { BoardSnapshot } from "./contract"

// Matches the CLI bar-format formatTokens: one decimal, trailing ".0" stripped.
const fmtTokens = (n: number) => {
  const trim = (x: number) => (Math.round(x * 10) / 10).toFixed(1).replace(/\.0$/, "")
  if (n >= 1e6) return `${trim(n / 1e6)}M`
  if (n >= 1e3) return `${trim(n / 1e3)}K`
  return `${n}`
}

const hitRatio = (read: number, input: number) => {
  const denom = read + input
  return denom > 0 ? (read / denom) * 100 : 0
}

// Up/down per row, computed against the previous poll (or previous request for req hit).
type CacheTrend = { req: boolean; session: boolean; subs: boolean; total: boolean }

type CacheStats = {
  reqHit: number
  sessionHit: number
  subsHit: number | null
  subsCount: number
  totalHit: number
  totalTokens: number
  cacheReadTotal: number
  cacheWriteTotal: number
  savedCost: number
  trend: CacheTrend
}

type PrevSnap = { sessionHit: number; subsHit: number | null; totalHit: number }

const Trend = (props: { up: boolean }) => (
  <span style={{ color: props.up ? "#7ec699" : "#d19a66" }}>{props.up ? "↑" : "↓"}</span>
)

const POLL_MS = 3000

type Anchor = { left: number; top: number; vw: number }

// Locate the composer body: the highest ancestor of the editor (within 6 levels) whose width is
// within 15% of the editor width and that contains a button. The plugin's slot lives elsewhere in
// the DOM, so the cache line is portalled into this body to be part of the composer flex flow.
const findComposerBody = (): { editor: HTMLElement; body: HTMLElement } | null => {
  const editor = document.querySelector<HTMLElement>('[contenteditable="true"]')
  if (!editor) return null
  const ew = editor.getBoundingClientRect().width
  if (!ew) return null
  let best: HTMLElement | null = null
  let node: HTMLElement | null = editor.parentElement
  for (let i = 0; node && i < 6; i++, node = node.parentElement) {
    const w = node.getBoundingClientRect().width
    if (w >= ew * 0.85 && w <= ew * 1.15 && node.querySelector("button")) best = node
  }
  return { editor, body: best ?? editor.parentElement ?? editor }
}

function CacheStatusLine(props: { ctx: Context }) {
  const [stats, setStats] = createSignal<CacheStats | null>(null)
  const [open, setOpen] = createSignal(false)
  const [mount, setMount] = createSignal<HTMLElement | null>(null)
  const [anchor, setAnchor] = createSignal<Anchor | null>(null)
  let button: HTMLButtonElement | undefined
  const inflight = new Set<string>()
  const lastAt = new Map<string, number>()
  const prevSnaps = new Map<string, PrevSnap>()

  // Last assistant message usages, oldest→newest, keeping only measurable hit rates.
  const messageHits = async (client: MountedSession["server"]["client"], id: string) => {
    const res = await client.message.list({ sessionID: id, type: "assistant", limit: 50 })
    const msgs = res.data as unknown as Array<{
      type: string
      time: { created: number }
      tokens?: { input?: number; cache?: { read?: number } }
    }>
    const hits: number[] = []
    for (const m of msgs
      .filter((m) => m.type === "assistant" && m.tokens)
      .sort((a, b) => a.time.created - b.time.created)) {
      const read = m.tokens!.cache?.read ?? 0
      const input = m.tokens!.input ?? 0
      if (read + input > 0) hits.push((read / (read + input)) * 100)
    }
    return hits
  }

  const load = async (session: MountedSession, force = false) => {
    const id = session.id
    if (inflight.has(id) || (!force && Date.now() - (lastAt.get(id) ?? 0) < POLL_MS)) return
    inflight.add(id)
    lastAt.set(id, Date.now())
    const client = session.server.client
    try {
      const info = await client.session.get({ sessionID: id })

      // Per-request hit: last two measurable assistant turns (fallback = session hit).
      let reqHit: number | null = null
      let prevReqHit: number | null = null
      try {
        const hits = await messageHits(client, id)
        if (hits.length) {
          reqHit = hits[hits.length - 1]
          if (hits.length > 1) prevReqHit = hits[hits.length - 2]
        }
      } catch {
        // message.list unavailable: fall back to the session aggregate
      }

      // Direct children only, capped at 50; failed gets are ignored.
      let subInput = 0
      let subRead = 0
      let subWrite = 0
      let subOut = 0
      let subReason = 0
      let subsCount = 0
      try {
        const kids = await client.session.list({ parentID: id, limit: 50 })
        subsCount = kids.data.length
        const results = await Promise.allSettled(
          kids.data.map((k) => client.session.get({ sessionID: k.id })),
        )
        for (const r of results) {
          if (r.status !== "fulfilled") continue
          const t = r.value.tokens
          subInput += t.input
          subRead += t.cache.read
          subWrite += t.cache.write
          subOut += t.output
          subReason += t.reasoning
        }
      } catch {
        // session.list unavailable: no subagent row data
      }

      if (props.ctx.sessions.current()?.id !== id) return
      const t = info.tokens
      const sessionHit = hitRatio(t.cache.read, t.input)
      const subsHit = subsCount > 0 ? hitRatio(subRead, subInput) : null
      const totalHit = hitRatio(t.cache.read + subRead, t.input + subInput)
      const totalTokens =
        t.input + t.output + t.reasoning + t.cache.read + t.cache.write +
        subInput + subOut + subReason + subRead + subWrite
      const prev = prevSnaps.get(id)
      const trend: CacheTrend = {
        req: prevReqHit === null ? true : (reqHit ?? sessionHit) >= prevReqHit,
        session: prev ? sessionHit >= prev.sessionHit : true,
        subs: subsHit === null ? true : prev?.subsHit != null ? subsHit >= prev.subsHit : true,
        total: prev ? totalHit >= prev.totalHit : true,
      }
      prevSnaps.set(id, { sessionHit, subsHit, totalHit })
      setStats({
        reqHit: reqHit ?? sessionHit,
        sessionHit,
        subsHit,
        subsCount,
        totalHit,
        totalTokens,
        cacheReadTotal: t.cache.read + subRead,
        cacheWriteTotal: t.cache.write + subWrite,
        savedCost: typeof info.cost === "number" && info.cost > 0 ? info.cost : 0,
        trend,
      })
    } catch {
      // server unreachable: keep the last stats
    } finally {
      inflight.delete(id)
    }
  }

  onMount(() => {
    const tick = () => {
      const session = props.ctx.sessions.current()
      if (!session) {
        setStats(null)
        setOpen(false)
        return
      }
      if (document.visibilityState === "visible") void load(session)
    }
    tick()
    const timer = setInterval(tick, POLL_MS)
    onCleanup(() => clearInterval(timer))
  })

  onMount(() => {
    let el: HTMLElement | null = null
    const attach = () => {
      if (el && el.isConnected) return
      const found = findComposerBody()
      if (!found) return
      if (el) {
        el.remove()
        el = null
        setMount(null)
      }
      const div = document.createElement("div")
      div.style.display = "block"
      div.style.width = "100%"
      div.style.flex = "none"
      const toolbar = Array.from(found.body.children).find(
        (child) => child !== found.editor && !child.contains(found.editor) && child.querySelector("button"),
      )
      if (toolbar) found.body.insertBefore(div, toolbar)
      else found.body.appendChild(div)
      el = div
      setMount(div)
    }
    attach()
    const timer = setInterval(attach, 500)
    onCleanup(() => {
      clearInterval(timer)
      el?.remove()
      el = null
      setMount(null)
    })
  })

  const placePopup = () => {
    if (!button) return
    const rect = button.getBoundingClientRect()
    setAnchor({ left: rect.left, top: rect.top, vw: window.innerWidth })
  }
  const toggle = () => {
    const next = !open()
    if (next) placePopup()
    setOpen(next)
  }
  onMount(() => {
    const onResize = () => {
      if (open()) placePopup()
    }
    window.addEventListener("resize", onResize)
    onCleanup(() => window.removeEventListener("resize", onResize))
  })

  // Load at once when the routed session changes, so the line does not wait for the next tick.
  createEffect(
    on(
      () => props.ctx.sessions.current()?.id,
      (id) => {
        setOpen(false)
        const session = props.ctx.sessions.current()
        if (id && session) void load(session, true)
      },
    ),
  )

  // Rows mirror the CLI formatExpandedLines layout (blank entries are spacers).
  const rows = () => {
    const s = stats()
    if (!s) return [] as Array<{ label: string; value: JSX.Element } | null>
    return [
      { label: "req hit", value: <>{s.reqHit.toFixed(1)}% <Trend up={s.trend.req} /></> },
      { label: "session total", value: <>{s.sessionHit.toFixed(1)}% <Trend up={s.trend.session} /></> },
      null,
      {
        label: "subagents",
        value:
          s.subsHit === null ? (
            <>--</>
          ) : (
            <>
              {s.subsHit.toFixed(1)}% <Trend up={s.trend.subs} /> ({s.subsCount})
            </>
          ),
      },
      null,
      {
        label: "total",
        value: (
          <>
            {fmtTokens(s.totalTokens)} tok ({s.totalHit.toFixed(1)}% <Trend up={s.trend.total} />)
          </>
        ),
      },
      { label: "cache", value: `${fmtTokens(s.cacheReadTotal)} tok` },
      null,
      { label: "saved cost", value: `$${s.savedCost.toFixed(2)}` },
    ]
  }

  const popupWidth = () => Math.min(320, (anchor()?.vw ?? 320) - 16)
  const popupLeft = () => {
    const a = anchor()!
    return Math.max(8, Math.min(a.left, a.vw - 8 - popupWidth()))
  }

  return (
    <Show when={mount()}>
      <Portal mount={mount()!}>
        <Show when={props.ctx.sessions.current() && stats()}>
          <button
            ref={button}
            type="button"
            aria-expanded={open()}
            aria-label="cache status"
            onClick={toggle}
            style={{
              display: "block",
              width: "100%",
              padding: "2px 12px 4px",
              border: "none",
              background: "transparent",
              color: "var(--color-textMuted, rgba(127,127,127,0.9))",
              "font-size": "13px",
              cursor: "pointer",
              "text-align": "left",
              "user-select": "none",
            }}
          >
            {fmtTokens(stats()!.totalTokens)} tok · cache hit {stats()!.reqHit.toFixed(1)}%{" "}
            <Trend up={stats()!.trend.req} /> ({stats()!.totalHit.toFixed(1)}% <Trend up={stats()!.trend.total} />)
          </button>
          <Show when={open() && anchor()}>
            <div
              role="dialog"
              aria-label="cache details"
              style={{
                position: "fixed",
                left: `${popupLeft()}px`,
                bottom: `${window.innerHeight - anchor()!.top + 6}px`,
                width: `${popupWidth()}px`,
                "max-width": "320px",
                "max-height": `${Math.max(80, anchor()!.top - 14)}px`,
                "overflow-y": "auto",
                "background-color": "#1e1e1e",
                color: "#eeeeee",
                border: "1px solid #444",
                "border-radius": "8px",
                "box-shadow": "0 8px 24px rgba(0,0,0,0.5)",
                padding: "10px 12px",
                "font-family": "monospace",
                "font-size": "12px",
                "z-index": 50,
              }}
            >
            <div style={{ "margin-bottom": "8px" }}>
              <strong style={{ "font-size": "12px", color: "#ffffff", "font-weight": 600 }}>
                {`Cache Hit (${stats()!.totalHit.toFixed(1)}% · ${fmtTokens(stats()!.totalTokens)} tok)`}
              </strong>
            </div>
            <div style={{ display: "grid", "grid-template-columns": "auto 1fr", "column-gap": "12px", "row-gap": "3px" }}>
              {rows().map((row) =>
                row === null ? (
                  <span style={{ "grid-column": "1 / -1", height: "6px" }} />
                ) : (
                  <>
                    <span style={{ color: "#9a9a9a" }}>{row.label}:</span>
                    <span style={{ color: "#ffffff", "text-align": "right" }}>{row.value}</span>
                  </>
                ),
              )}
            </div>
          </div>
          </Show>
        </Show>
      </Portal>
    </Show>
  )
}

export default Plugin.define({
  i18n: {
    en: {
      title: "Board",
      "board.refresh": "Refresh",
      "board.loading": "Loading…",
      "board.error": "Could not load board",
      "board.tasks": "Tasks",
      "board.messages": "Messages",
      "board.working": "Working",
      "board.ready": "Ready",
      "board.review": "Review",
      "board.done": "Done",
      "board.notasks": "No tasks.",
      "board.nomessages": "No messages.",
      "board.close": "Close",
    },
  },
  async main(ctx) {
    const fs = await import("node:fs/promises")
    const os = await import("node:os")
    const path = await import("node:path")

    const readJson = async (file: string): Promise<unknown> => {
      try {
        return JSON.parse(await fs.readFile(file, "utf8"))
      } catch {
        return null
      }
    }
    const sanitize = (value: unknown) => String(value ?? "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 128) || "default"

    ctx.provide(BoardSnapshot, {
      snapshot: async (sessionID) => {
        const dir = path.join(os.homedir(), ".local", "share", "opencode", "board")
        const key = sanitize(sessionID)
        const bind = (await readJson(path.join(dir, "bind.json"))) as Record<string, unknown> | null
        const entry = bind?.[key]
        const aliases = bind && typeof bind.aliases === "object" && bind.aliases ? (bind.aliases as Record<string, unknown>) : {}
        const bound =
          typeof entry === "string" ? entry : entry && typeof entry === "object" ? (entry as { root?: string }).root : undefined
        const root = String(bound || aliases[key] || sessionID)
        const tasks = (await readJson(path.join(dir, `${root}.tasks.json`))) as
          | { tasks?: Record<string, unknown> }
          | null
        const board = (await readJson(path.join(dir, `${root}.json`))) as { messages?: unknown[] } | null
        return {
          root,
          tasks: Object.values(tasks?.tasks ?? {}),
          messages: board?.messages ?? [],
        }
      },
    })
  },
  setup(ctx) {
    ctx.add(Slot, {
      at: "window.bottom",
      render: () => <CacheStatusLine ctx={ctx} />,
    })

    const tab: PanelTab = {
      id: "board",
      pinned: true,
      closable: false,
      get title() {
        return ctx.t("title")
      },
    }

    ctx.add(Panel, {
      id: "board",
      region: "side",
      wide: true,
      width: "narrow",
      mobile: {
        title: ctx.t("title"),
        order: 100,
        kind: "tab",
        icon: "server",
      },
      list: (): PanelTab[] => [tab],
      render: (props) => (
        <BoardPanel
          session={props.session}
          t={ctx.t}
          snapshot={(sessionID) => ctx.main(BoardSnapshot).snapshot(sessionID)}
          openSession={(id) => ctx.tabs.open({ server: props.session.server.id, id }, { focus: true })}
        />
      ),
    })
  },
})
