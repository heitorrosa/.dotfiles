import { createEffect, createMemo, createSignal, For, onCleanup, onMount, Show } from "solid-js"
import { render } from "solid-js/web"
import {
  activeChannel,
  channelLabel,
  channelList,
  channelMessages,
  channelsViewOpen,
  closeChannelsView,
  getChannel,
  markChannelRead,
  sendMessage,
  setActiveChannel,
} from "./channels-state"
import { detectTrigger, tokenKey, type ComposerTrigger } from "./channels-trigger"
import { ArrowUp } from "./icons"

type Rect = { left: number; top: number; width: number; height: number }

const sidebarEl = (): HTMLElement | null =>
  document.querySelector<HTMLElement>("#vertical-tabs-sidebar") ??
  document.querySelector<HTMLElement>('[data-slot="vertical-tabs-sidebar"]')

// The shell lays the sidebar and the main viewer side by side (next sibling).
const findMain = (): HTMLElement | null => {
  const sidebar = sidebarEl()
  const usable = (el: Element | null): HTMLElement | null => {
    const h = el as HTMLElement | null
    if (!h) return null
    const r = h.getBoundingClientRect()
    return r.width > 0 && r.height > 0 ? h : null
  }
  return usable(sidebar?.nextElementSibling ?? null) ?? usable(document.querySelector("main"))
}

const fallbackRect = (): Rect => ({
  left: 0,
  top: 40,
  width: window.innerWidth,
  height: Math.max(0, window.innerHeight - 40),
})

type PickItem = {
  key: string
  label: string
  hint: string
  insert?: string
  mention?: string
  run?: () => void
}

const COMMANDS: Array<{ name: string; hint: string }> = [
  { name: "members", hint: "list members with short ids" },
  { name: "leave", hint: "leave this channel" },
  { name: "help", hint: "show composer commands" },
]

const shortId = (id: string): string => `#${id.slice(-4)}`

// Session titles replace the label#last4 suffix when the main process resolved one.
type NamedMember = { member_id: string; label: string; title?: string }
const memberName = (m: NamedMember): string => m.title || `${m.label} ${shortId(m.member_id)}`

const clock = (): string =>
  new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })

// Module init runs in the Electron main process (no window). Start with a zero rect and
// let renderer code paths fill it via compute()/fallbackRect().
let lastRect: Rect = { left: 0, top: 40, width: 0, height: 0 }
export const getLastRect = (): Rect => lastRect

function ChannelsView() {
  const channel = createMemo(() => getChannel(activeChannel()))
  const messages = createMemo(() => channelMessages(activeChannel()))
  const members = createMemo(() => channel()?.members ?? [])
  const sub = createMemo(() => {
    const c = channel()
    if (!c) return ""
    if (c.unread > 0) return `${c.unread} unread`
    return `${c.members.length} member${c.members.length === 1 ? "" : "s"}`
  })
  const [input, setInput] = createSignal("")
  const [rect, setRect] = createSignal<Rect>(lastRect)
  // Escape closes the menu for the current token only; editing the token reopens it.
  const [index, setIndex] = createSignal(0)
  const [closedKey, setClosedKey] = createSignal<string | null>(null)
  const [draftMentions, setDraftMentions] = createSignal<Array<{ id: string; label: string }>>([])
  const [notices, setNotices] = createSignal<Array<{ id: number; text: string }>>([])
  let noticeId = 0
  let inputEl: HTMLInputElement | undefined
  let scrollEl: HTMLDivElement | undefined

  const compute = () => {
    const main = findMain()
    if (main) {
      const r = main.getBoundingClientRect()
      if (r.width > 0 && r.height > 0) {
        lastRect = { left: r.left, top: r.top, width: r.width, height: r.height }
        setRect(lastRect)
        return
      }
    }
    lastRect = fallbackRect()
    setRect(lastRect)
  }

  const trigger = createMemo(() => detectTrigger(input()))

  const notice = (text: string) =>
    setNotices((rows) => [...rows, { id: ++noticeId, text: `${clock()}  ${text}` }])

  const runCommand = (name: string) => {
    if (name === "members") {
      const c = channel()
      if (!c) return notice("No channel selected.")
      const rows = c.members.map((m) => memberName(m))
      notice(`Members of ${channelLabel(c)}: ${rows.length ? rows.join(", ") : "none"}`)
      return
    }
    if (name === "leave") {
      // No GUI bridge for the user seat: channel_leave is agent-only on the server.
      notice(`Cannot leave ${channelLabel(channel())} from the composer: no leave bridge for the user seat.`)
      return
    }
    notice("Commands: /members, /leave, /help. Type @ to mention, # to switch channel.")
  }

  const items = createMemo<PickItem[]>(() => {
    const t = trigger()
    if (!t) return []
    const q = t.query.toLowerCase()
    if (t.kind === "member") {
      const out: PickItem[] = []
      if ("all".includes(q)) {
        out.push({ key: "@all", label: "all", hint: "everyone", insert: "@all ", mention: "@all" })
      }
      for (const m of members()) {
        const title = (m as NamedMember).title ?? ""
        if (
          !(m.label.toLowerCase().includes(q) ||
            title.toLowerCase().includes(q) ||
            m.member_id.toLowerCase().includes(q))
        ) continue
        const label = title || m.label
        out.push({
          key: m.member_id,
          label,
          hint: title ? "" : shortId(m.member_id),
          insert: `@${label} `,
          mention: m.member_id,
        })
      }
      return out
    }
    if (t.kind === "channel") {
      return channelList()
        .filter((c) => c.name.toLowerCase().includes(q) || c.id.toLowerCase().includes(q))
        .map((c) => ({
          key: c.id,
          label: channelLabel(c),
          hint: c.id === activeChannel() ? "current" : "switch",
          run: () => {
            setActiveChannel(c.id)
            setDraftMentions([])
          },
        }))
    }
    return COMMANDS.filter((c) => c.name.startsWith(q)).map((c) => ({
      key: `/${c.name}`,
      label: `/${c.name}`,
      hint: c.hint,
      run: () => runCommand(c.name),
    }))
  })

  const open = createMemo(() => {
    const t = trigger()
    return !!t && items().length > 0 && closedKey() !== tokenKey(t as ComposerTrigger)
  })

  const activeIndex = createMemo(() => {
    const n = items().length
    return n ? Math.min(index(), n - 1) : 0
  })

  const selected = createMemo(() => items()[activeIndex()])

  const close = () => {
    const t = trigger()
    if (t) setClosedKey(tokenKey(t))
  }

  const move = (delta: number) => {
    const n = items().length
    if (!n) return
    setIndex((i) => (i + delta + n) % n)
  }

  // Replaces the trigger token with insert and places the caret after it.
  const replaceToken = (insert: string) => {
    const t = trigger()
    if (!t) return
    const value = input()
    setInput(value.slice(0, t.start) + insert + value.slice(t.end))
    setClosedKey(null)
    queueMicrotask(() => {
      const el = inputEl
      if (!el) return
      el.focus()
      const pos = t.start + insert.length
      el.setSelectionRange(pos, pos)
    })
  }

  const choose = (item: PickItem | undefined) => {
    if (!item) return
    const mention = item.mention
    if (mention != null) {
      setDraftMentions((rows) =>
        rows.some((m) => m.id === mention) ? rows : [...rows, { id: mention, label: item.label }],
      )
    }
    if (item.run) {
      replaceToken("")
      item.run()
      return
    }
    replaceToken(item.insert ?? "")
  }

  const send = async () => {
    const text = input()
    if (!text.trim()) return
    // A mention counts only while its inserted token is still in the text.
    const ids = draftMentions()
      .filter((m) => text.includes(`@${m.label}`))
      .map((m) => m.id)
    if (await sendMessage(text, ids.length ? ids : undefined)) {
      setInput("")
      setDraftMentions([])
      setClosedKey(null)
    }
  }

  const onKeyDown = (e: KeyboardEvent) => {
    const isOpen = open()
    if (isOpen && (e.key === "ArrowDown" || (e.key === "n" && e.ctrlKey))) {
      e.preventDefault()
      move(1)
      return
    }
    if (isOpen && (e.key === "ArrowUp" || (e.key === "p" && e.ctrlKey))) {
      e.preventDefault()
      move(-1)
      return
    }
    if (isOpen && (e.key === "Enter" || e.key === "Tab")) {
      e.preventDefault()
      choose(selected())
      return
    }
    if (isOpen && e.key === "Escape") {
      e.preventDefault()
      close()
      return
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  const onScroll = (e: Event) => {
    const el = e.currentTarget as HTMLDivElement
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 8) markChannelRead(activeChannel())
  }

  // Auto-scroll to the newest message whenever the list or channel changes. Landing on
  // the bottom means the newest message is visible, so the user cursor advances too.
  createEffect(() => {
    void messages().length
    void activeChannel()
    void notices().length
    queueMicrotask(() => {
      if (scrollEl) {
        scrollEl.scrollTop = scrollEl.scrollHeight
        markChannelRead(activeChannel())
      }
    })
  })

  onMount(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && channelsViewOpen()) closeChannelsView()
    }
    window.addEventListener("keydown", onKey)
    onCleanup(() => window.removeEventListener("keydown", onKey))
  })

  // Track the main viewer's rect; sidebar toggling or window resize repositions the overlay.
  onMount(() => {
    let ro: ResizeObserver | null = null
    let observed: Element[] = []
    const attach = () => {
      const targets = [sidebarEl(), findMain()].filter((el): el is HTMLElement => !!el)
      const changed = targets.length !== observed.length || targets.some((t, i) => t !== observed[i])
      if (!changed) return
      ro?.disconnect()
      ro = new ResizeObserver(() => compute())
      for (const t of targets) ro.observe(t)
      observed = targets
      compute()
    }
    const onResize = () => compute()
    window.addEventListener("resize", onResize)
    attach()
    compute()
    const timer = setInterval(attach, 500) // pick up a sidebar that mounts after setup
    onCleanup(() => {
      clearInterval(timer)
      window.removeEventListener("resize", onResize)
      ro?.disconnect()
    })
  })

  return (
    <Show when={channelsViewOpen()}>
      <div
        class="ch-root ch-view"
        style={{
          position: "fixed",
          left: `${rect().left}px`,
          top: `${rect().top}px`,
          width: `${rect().width}px`,
          height: `${rect().height}px`,
          "z-index": 900,
        }}
      >
        <div class="ch-view-header">
          <button type="button" class="ch-btn ch-btn-outline" onClick={closeChannelsView}>
            ← Back to session
          </button>
          <strong class="ch-title">{channelLabel(channel())}</strong>
          <span class="ch-sub">{sub()}</span>
        </div>

        <div class="ch-view-body">
          <div class="ch-content">
            <div ref={scrollEl} class="ch-thread ch-scroll" onScroll={onScroll}>
              <div class="ch-thread-inner">
                <Show
                  when={messages().length > 0}
                  fallback={<span class="ch-empty">No messages yet.</span>}
                >
                  <For each={messages()}>
                    {(m) => (
                      <div class="ch-msg" data-user={m.from === "user" ? "" : undefined}>
                        <div class="ch-msg-meta">
                          <span class="ch-msg-author">{m.author}</span>
                          <span>{m.at}</span>
                        </div>
                        <span class="ch-msg-text">{m.text}</span>
                      </div>
                    )}
                  </For>
                </Show>
                <For each={notices()}>{(n) => <div class="ch-msg-notice">{n.text}</div>}</For>
              </div>
            </div>

            <div class="ch-view-foot">
              <div class="ch-foot-inner">
                <div class="ch-composer-wrap">
                  <Show when={open()}>
                    <ul class="ch-picker" id="ch-composer-listbox" role="listbox" aria-label="Mentions and commands">
                      <For each={items()}>
                        {(item, i) => (
                          <li
                            id={`ch-composer-option-${i()}`}
                            class="ch-pick"
                            role="option"
                            aria-selected={i() === activeIndex()}
                            data-active={i() === activeIndex() ? "" : undefined}
                            onMouseEnter={() => setIndex(i())}
                            onMouseDown={(e) => {
                              e.preventDefault()
                              choose(item)
                            }}
                          >
                            <span class="ch-pick-label">{item.label}</span>
                            <span class="ch-pick-hint">{item.hint}</span>
                          </li>
                        )}
                      </For>
                    </ul>
                  </Show>
                  <div class="ch-composer">
                    <input
                      ref={inputEl}
                      class="ch-composer-editor"
                      type="text"
                      value={input()}
                      placeholder={`Message ${channelLabel(channel())}`}
                      role="combobox"
                      aria-expanded={open()}
                      aria-controls="ch-composer-listbox"
                      aria-autocomplete="list"
                      aria-activedescendant={open() ? `ch-composer-option-${activeIndex()}` : undefined}
                      onInput={(e) => {
                        setInput(e.currentTarget.value)
                        setIndex(0)
                        setClosedKey(null)
                      }}
                      onBlur={() => {
                        if (open()) close()
                      }}
                      onKeyDown={onKeyDown}
                    />
                    <button
                      class="ch-send"
                      type="button"
                      onClick={() => void send()}
                      disabled={input().trim().length === 0}
                      aria-label="Send"
                      title="Send"
                    >
                      <ArrowUp />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Show>
  )
}

// Mounted once at body level. Idempotent: a second call returns the same disposer.
let disposer: (() => void) | null = null

export const mountChannelsView = (): (() => void) => {
  if (disposer) return disposer
  const host = document.createElement("div")
  document.body.appendChild(host)
  const unmount = render(() => <ChannelsView />, host)
  disposer = () => {
    unmount()
    host.remove()
    disposer = null
  }
  return disposer
}
