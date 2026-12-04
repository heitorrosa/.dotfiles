import { createEffect, createRoot } from "solid-js"
import { activeChannel, channelLabel, channelList, type Channel } from "./channels-state"

// GUI half ported from plugins/channels-sample. Inserts a self-contained channels
// block as the immediate previous sibling of the desktop session-list container,
// re-anchors via MutationObserver, and reports each attempt for server-side checks.

// Host theme tokens only (--v2-*). Registered once through ctx.add(Style, channelsCss)
// in gui.tsx; every selector is scoped under .ch-root so nothing leaks into the host.
export const channelsCss = `
.ch-root{font-family:var(--font-family-sans);color:var(--v2-text-text-base);box-sizing:border-box}
.ch-root *,.ch-root *::before,.ch-root *::after{box-sizing:border-box}

/* sidebar block */
.ch-block{display:flex;flex-direction:column;flex:0 0 auto;margin:2px 0 6px}
.ch-block-header{display:flex;align-items:center;gap:6px;height:28px;padding:0 8px;font-size:13px;line-height:var(--line-height-compact);font-weight:var(--font-weight-medium);color:var(--v2-text-text-muted);cursor:pointer;user-select:none}
.ch-block-header:hover{color:var(--v2-text-text-base)}
.ch-block-chevron{font-size:10px;line-height:1;transition:transform .12s}
.ch-block-body{display:flex;flex-direction:column;gap:1px;padding:0 0 4px;max-height:40vh;overflow-y:auto;min-height:0}
.ch-row{position:relative;display:flex;align-items:center;gap:8px;width:100%;height:28px;flex:0 0 auto;padding:0 8px;border:0;border-radius:6px;font-family:var(--font-family-sans);font-size:13px;line-height:var(--line-height-compact);font-weight:var(--font-weight-medium);text-align:start;color:var(--v2-text-text-faint);background:linear-gradient(var(--_ov,transparent),var(--_ov,transparent)),var(--v2-background-bg-deep);cursor:pointer;user-select:none}
.ch-row:hover{--_ov:var(--v2-overlay-simple-overlay-hover);color:var(--v2-text-text-base)}
.ch-row:active,.ch-row[data-state=pressed]{--_ov:var(--v2-overlay-simple-overlay-pressed);color:var(--v2-text-text-base)}
.ch-row[data-active]{background:var(--v2-background-bg-layer-02);color:var(--v2-text-text-base)}
.ch-row:focus-visible{outline:2px solid var(--v2-border-border-focus);outline-offset:-2px}
.ch-row-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ch-row-meta{font-size:12px;line-height:18px;color:var(--v2-text-text-faint);flex-shrink:0}

/* buttons */
.ch-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:28px;padding:0 11px;border:0;border-radius:6px;background:transparent;color:var(--v2-text-text-base);font-family:var(--font-family-sans);font-size:13px;font-weight:var(--font-weight-medium);line-height:20px;cursor:pointer}
.ch-btn:hover{background:var(--v2-overlay-simple-overlay-hover)}
.ch-btn:active{background:var(--v2-overlay-simple-overlay-pressed)}
.ch-btn:focus-visible{outline:2px solid var(--v2-border-border-focus);outline-offset:-2px}
.ch-btn-outline{border:1px solid var(--v2-border-border-base);background:var(--v2-background-bg-deep)}
.ch-btn-outline:hover{background:linear-gradient(var(--v2-overlay-simple-overlay-hover),var(--v2-overlay-simple-overlay-hover)),var(--v2-background-bg-deep)}
.ch-title{font-size:13px;font-weight:var(--font-weight-medium);color:var(--v2-text-text-base);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ch-sub{font-size:12px;line-height:18px;color:var(--v2-text-text-faint)}

/* messages */
.ch-msg{display:flex;flex-direction:column;gap:4px;width:100%;font-size:13px;line-height:20px;color:var(--v2-text-text-base)}
.ch-msg-meta{display:flex;gap:4px;align-items:center;font-size:12px;line-height:18px;color:var(--v2-text-text-faint)}
.ch-msg-author{font-weight:var(--font-weight-medium);color:var(--v2-text-text-faint)}
.ch-msg-text{white-space:pre-wrap;overflow-wrap:break-word;unicode-bidi:plaintext}
.ch-msg[data-user]{align-items:flex-end}
.ch-msg[data-user] .ch-msg-meta{justify-content:flex-end}
.ch-msg[data-user] .ch-msg-text{display:inline-block;max-width:min(82%,64ch);padding:8px 12px;border-radius:10px;background:var(--v2-background-bg-layer-02)}
.ch-empty{font-size:13px;line-height:20px;color:var(--v2-text-text-faint)}

/* composer */
.ch-composer{display:flex;align-items:flex-end;gap:8px;width:100%;padding:8px 8px 8px 16px;border-radius:12px;background:var(--v2-background-bg-base);box-shadow:var(--v2-elevation-raised)}
.ch-composer-editor{flex:1 1 auto;min-width:0;padding:8px 0;border:0;outline:none;background:transparent;font-family:var(--font-family-sans);font-size:13px;font-weight:440;line-height:20px;color:var(--v2-text-text-base)}
.ch-composer-editor::placeholder{color:var(--v2-text-text-faint)}
.ch-send{display:inline-flex;align-items:center;justify-content:center;width:28px;min-width:28px;height:28px;flex:0 0 auto;padding:0;border:0;border-radius:6px;cursor:pointer;color:#000;box-shadow:var(--v2-elevation-button-contrast);background-image:linear-gradient(180deg,var(--v2-alpha-light-20),var(--v2-alpha-light-0)),linear-gradient(90deg,var(--v2-background-bg-icon-button-contrast),var(--v2-background-bg-icon-button-contrast))}
.ch-send:disabled{opacity:.5;cursor:not-allowed}
.ch-send:focus-visible{outline:2px solid var(--v2-border-border-focus);outline-offset:-2px}

/* composer trigger combobox (@ members, # channels, / commands) */
.ch-composer-wrap{position:relative;width:100%}
.ch-picker{position:absolute;left:0;right:0;bottom:calc(100% + 6px);z-index:5;margin:0;padding:4px;list-style:none;max-height:min(280px,50vh);overflow-y:auto;border:1px solid var(--v2-border-border-muted);border-radius:8px;background:var(--v2-background-bg-layer-01);box-shadow:var(--v2-elevation-floating)}
.ch-pick{display:flex;align-items:center;gap:8px;min-height:28px;padding:4px 8px;border-radius:6px;font-family:var(--font-family-sans);font-size:13px;line-height:18px;color:var(--v2-text-text-base);cursor:pointer;user-select:none}
.ch-pick:hover{background:var(--v2-overlay-simple-overlay-hover)}
.ch-pick[data-active]{background:var(--v2-overlay-simple-overlay-hover)}
.ch-pick-label{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ch-pick-hint{flex:0 0 auto;font-size:12px;line-height:18px;color:var(--v2-text-text-faint);font-variant-numeric:tabular-nums}
.ch-msg-notice{font-size:12px;line-height:18px;color:var(--v2-text-text-muted);background:var(--v2-background-bg-layer-01);border-radius:6px;padding:6px 10px;white-space:pre-wrap;overflow-wrap:break-word}

/* side panel */
.ch-panel{display:flex;flex-direction:column;height:100%;min-height:0;background:var(--v2-background-bg-base)}
.ch-panel-header{display:flex;align-items:baseline;gap:8px;padding:8px 12px;border-bottom:1px solid var(--v2-border-border-base);flex-shrink:0}
.ch-panel-body{flex:1 1 auto;min-height:0;overflow-y:auto;display:flex;flex-direction:column;gap:14px;padding:12px}
.ch-panel-foot{flex-shrink:0;padding:8px 12px}

/* full main view */
.ch-view{display:flex;flex-direction:column;background:var(--v2-background-bg-base);color:var(--v2-text-text-base);overflow:hidden}
.ch-view-header{display:flex;align-items:center;gap:12px;height:36px;flex:0 0 auto;padding:0 12px;background:var(--v2-background-bg-base);border-bottom:1px solid var(--v2-border-border-base)}
.ch-view-body{display:flex;flex:1 1 auto;min-height:0}
.ch-content{display:flex;flex-direction:column;flex:1 1 auto;min-width:0;min-height:0}
.ch-thread{flex:1 1 auto;min-height:0;overflow-y:auto;padding:24px}
.ch-thread-inner{width:100%;max-width:760px;margin:0 auto;display:flex;flex-direction:column;gap:16px}
.ch-view-foot{flex-shrink:0;padding:12px 24px 16px}
.ch-foot-inner{width:100%;max-width:760px;margin:0 auto}
.ch-scroll{scrollbar-width:thin}
@media (prefers-reduced-motion:reduce){.ch-root *{transition:none!important}}
`

const PLUGIN_ID = "channels-sample"
const ANCHOR = '[data-slot="vertical-tabs-mount"]'
const WINDOW_KEY = Symbol.for("opencode.channels.inject")
const MIN_GAP_MS = 250
const POLL_MS = 500
const RECT_TOLERANCE = 2
// The session-list container. Class order is irrelevant to a compound selector.
const LIST = ".flex.min-h-0.flex-1.flex-col.gap-1"

type Rect = { h: number; w: number; top: number }
type ReconcileEvent = {
  phase: "reconcile"
  mounted: boolean
  inserted: boolean
  error: string | null
  anchor: boolean
  list: boolean
  html?: string
  rect?: Rect
  containerRect?: Rect
  visible?: boolean
}
type Event = { phase: "setup" } | ReconcileEvent

const rowMeta = (c: Channel): string => {
  if (c.archived) return "archived"
  if (c.unread > 0) return `${c.unread} new`
  return ""
}

export function installChannels(
  report: (evt: Event) => void,
  openChannel: (id: string) => void,
): () => void {
  if (typeof window === "undefined" || typeof document === "undefined") return () => {}

  // One instance per window: claim the symbol synchronously, before any DOM work. A
  // previous instance (hot reload re-evaluated the module) built rows that close over
  // its own signals, so dispose it and build a fresh block for this instance instead
  // of returning a disposer whose rows drive a store this instance no longer owns.
  const host = window as unknown as Record<symbol, (() => void) | undefined>
  const existing = host[WINDOW_KEY]
  if (existing) existing()

  const safeReport = (evt: Event) => {
    try {
      report(evt)
    } catch {
      // never throw into the host from reporting
    }
  }

  let block: HTMLElement | null = null
  let blockDispose: (() => void) | null = null
  let observer: MutationObserver | null = null
  let lastError: string | null = null
  let disposed = false
  let rafId = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let poll: ReturnType<typeof setInterval> | undefined
  let lastRun = 0
  let lastReport: ReconcileEvent | null = null

  const fail = (e: unknown) => {
    lastError = e instanceof Error ? e.message : String(e)
  }

  const dispose = () => {
    if (disposed) return
    disposed = true
    if (timer !== undefined) clearTimeout(timer)
    if (rafId !== 0) cancelAnimationFrame(rafId)
    if (poll !== undefined) clearInterval(poll)
    timer = undefined
    rafId = 0
    poll = undefined
    try {
      observer?.disconnect()
    } catch (e) {
      fail(e)
    }
    observer = null
    try {
      blockDispose?.()
    } catch (e) {
      fail(e)
    }
    blockDispose = null
    try {
      block?.remove()
    } catch (e) {
      fail(e)
    }
    block = null
    lastReport = null
    delete host[WINDOW_KEY]
  }

  // Claim the window slot before any DOM work; a concurrent/second instance returns this.
  host[WINDOW_KEY] = dispose

  // Remove every channels block left by a previous module instance, keeping exactly one.
  const sweepStale = () => {
    for (const stale of Array.from(
      document.querySelectorAll<HTMLElement>("[data-channels-block],[data-channels-sample]"),
    )) {
      if (stale !== block) stale.remove()
    }
  }
  sweepStale()
  safeReport({ phase: "setup" })

  const makeBlock = (): HTMLElement => {
    const el = document.createElement("div")
    el.setAttribute("data-channels-sample", "")
    el.setAttribute("data-channels-block", "")
    el.setAttribute("data-plugin-id", PLUGIN_ID)
    el.className = "ch-root ch-block"

    const header = document.createElement("div")
    header.className = "ch-block-header"
    const chevron = document.createElement("span")
    chevron.textContent = "\u25BE"
    chevron.className = "ch-block-chevron"
    const title = document.createElement("span")
    title.textContent = "Channels"
    header.appendChild(chevron)
    header.appendChild(title)

    const body = document.createElement("div")
    body.className = "ch-block-body"

    // Rows are rebuilt from the live channel store every time it changes; the effect also
    // tracks activeChannel so the highlight follows the open channel.
    blockDispose = createRoot((dispose) => {
      createEffect(() => {
        const list = channelList()
        const active = activeChannel()
        const rows: HTMLElement[] = []
        for (const channel of list) {
          const r = document.createElement("div")
          r.setAttribute("data-channel-id", channel.id)
          r.setAttribute("role", "button")
          r.setAttribute("tabindex", "0")
          r.className = "ch-row"
          if (channel.id === active) r.setAttribute("data-active", "")
          if (channel.archived) r.setAttribute("data-archived", "")
          r.addEventListener("click", () => openChannel(channel.id))
          r.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " " || e.key === "Spacebar") {
              e.preventDefault()
              openChannel(channel.id)
            }
          })
          const name = document.createElement("span")
          name.textContent = channelLabel(channel)
          name.className = "ch-row-name"
          const meta = document.createElement("span")
          meta.textContent = rowMeta(channel)
          meta.className = "ch-row-meta"
          r.appendChild(name)
          r.appendChild(meta)
          rows.push(r)
        }
        if (rows.length === 0) {
          const empty = document.createElement("span")
          empty.className = "ch-empty"
          empty.textContent = "No channels."
          rows.push(empty)
        }
        body.replaceChildren(...rows)
      })
      return dispose
    })

    let collapsed = false
    header.addEventListener("click", () => {
      collapsed = !collapsed
      body.style.display = collapsed ? "none" : "flex"
      chevron.style.transform = collapsed ? "rotate(-90deg)" : ""
    })

    el.appendChild(header)
    el.appendChild(body)
    return el
  }

  const findContainer = (): { list: HTMLElement; mount: HTMLElement } | null => {
    const mounts = document.querySelectorAll<HTMLElement>(ANCHOR)
    for (const mount of Array.from(mounts)) {
      const list = mount.querySelector<HTMLElement>(LIST)
      if (list) return { list, mount }
    }
    return null
  }

  const rectMoved = (a?: Rect, b?: Rect): boolean => {
    if (!a || !b) return !!a !== !!b
    return (
      Math.abs(a.h - b.h) > RECT_TOLERANCE ||
      Math.abs(a.w - b.w) > RECT_TOLERANCE ||
      Math.abs(a.top - b.top) > RECT_TOLERANCE
    )
  }

  // Report a state transition or a real (>2px) layout move; mutation noise is dropped.
  const changed = (evt: ReconcileEvent): boolean => {
    const prev = lastReport
    if (!prev) return true
    return (
      evt.mounted !== prev.mounted ||
      evt.inserted !== prev.inserted ||
      evt.visible !== prev.visible ||
      evt.anchor !== prev.anchor ||
      evt.list !== prev.list ||
      evt.error !== prev.error ||
      rectMoved(evt.rect, prev.rect) ||
      rectMoved(evt.containerRect, prev.containerRect)
    )
  }

  const reconcile = () => {
    lastError = null
    let mounted = false
    let inserted = false
    let anchor = false
    let list = false
    let html: string | undefined
    let container: HTMLElement | null = null
    try {
      const found = findContainer()
      const mounts = document.querySelectorAll<HTMLElement>(ANCHOR)
      anchor = mounts.length > 0
      list = !!found
      if (!found) {
        if (mounts.length > 0) html = mounts[0].innerHTML.slice(0, 600)
      } else {
        container = found.list
        if (!container.parentNode) {
          // parentless: nothing to anchor against this pass
        } else if (!block) {
          sweepStale()
          block = makeBlock()
          container.parentNode.insertBefore(block, container)
          inserted = true
          mounted = block.isConnected && block.nextElementSibling === container
          // Never allow duplicates: keep the live block, drop any others.
          const blocks = Array.from(document.querySelectorAll<HTMLElement>("[data-channels-block]"))
          if (blocks.length > 1) {
            const keep = block && blocks.includes(block) ? block : blocks[0]
            for (const b of blocks) if (b !== keep) b.remove()
            block = keep
          }
        } else if (
          block.parentNode === container.parentNode &&
          block.nextElementSibling === container
        ) {
          // Already the immediate previous sibling: never duplicate.
          mounted = true
        } else {
          container.parentNode.insertBefore(block, container)
          inserted = true
          mounted = block.isConnected && block.nextElementSibling === container
        }
      }
    } catch (e) {
      fail(e)
    }
    const evt: ReconcileEvent = { phase: "reconcile", mounted, inserted, error: lastError, anchor, list }
    if (!list && html !== undefined) evt.html = html
    try {
      if (block) {
        const r = block.getBoundingClientRect()
        evt.rect = { h: r.height, w: r.width, top: r.top }
        const cs = window.getComputedStyle(block)
        evt.visible = cs.visibility !== "hidden" && cs.display !== "none" && r.height > 0
      }
      if (container) {
        const cr = container.getBoundingClientRect()
        evt.containerRect = { h: cr.height, w: cr.width, top: cr.top }
      }
    } catch (e) {
      fail(e)
    }
    if (changed(evt)) {
      lastReport = evt
      safeReport(evt)
    }
  }

  // Coalesce: one rAF per burst, at least 250 ms between runs, overlapping runs dropped.
  const schedule = () => {
    if (disposed || rafId !== 0 || timer !== undefined) return
    const wait = Math.max(0, MIN_GAP_MS - (Date.now() - lastRun))
    timer = setTimeout(() => {
      timer = undefined
      rafId = requestAnimationFrame(() => {
        rafId = 0
        lastRun = Date.now()
        reconcile()
        arm()
      })
    }, wait)
  }

  // Observe only the sidebar anchor subtree, never documentElement. The 500 ms interval
  // is the safety net that re-arms when the anchor/block is unmounted by a tab switch.
  const arm = () => {
    observer?.disconnect()
    observer = null
    const mount = document.querySelector<HTMLElement>(ANCHOR)
    if (!mount) return
    observer = new MutationObserver(schedule)
    observer.observe(mount, { childList: true, subtree: true })
  }

  try {
    reconcile()
    arm()
    poll = setInterval(schedule, POLL_MS)
  } catch (e) {
    fail(e)
  }

  return dispose
}
