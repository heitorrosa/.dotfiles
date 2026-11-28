import { createEffect, createSignal, For, on, onCleanup, onMount, Show } from "solid-js"
import type { MountedSession } from "@opencode/plugin/gui"

export interface BoardTask {
  id: string
  title?: string
  status?: string
  agent?: string
  attempts?: number
  session?: string
  session_id?: string
  worktree?: string | { path?: string; branch?: string; id?: string }
  deps?: string[] | string
  files_touched?: string[] | string
  evidence?: string
  last_verdict?: string
  created_at?: number
  updated_at?: number
  ended_at?: number
}

export interface BoardMessage {
  seq?: number
  id?: string
  from?: string
  to?: string
  type?: string
  body?: string
  ts?: number
}

export interface BoardData {
  root?: string
  tasks: BoardTask[]
  messages: BoardMessage[]
}

export interface ChildSession {
  id: string
  title?: string
  agent?: string
  parentID?: string
  busy?: boolean
  outcome?: string
}

export interface BoardPanelProps {
  session: MountedSession
  snapshot(sessionID: string): Promise<unknown>
  openSession(sessionID: string): void
  t(key: string): string
}

type Selected = { kind: "task"; task: BoardTask } | { kind: "message"; message: BoardMessage }
type View = "columns" | "pipeline" | "done"

const buttonStyle = {
  display: "inline-flex",
  "align-items": "center",
  "justify-content": "center",
  padding: "3px 8px",
  border: "1px solid rgba(127,127,127,0.35)",
  "border-radius": "6px",
  background: "rgba(127,127,127,0.10)",
  color: "inherit",
  cursor: "pointer",
  "font-size": "11px",
  "line-height": 1.4,
} as const

const linkStyle = {
  ...buttonStyle,
  background: "transparent",
  border: "none",
  padding: 0,
  "text-align": "left",
  "text-decoration": "underline",
  color: "var(--color-primary,#60a5fa)",
  "font-size": "inherit",
} as const

const COLUMNS: { key: string; statuses: string[] }[] = [
  { key: "board.ready", statuses: ["ready", "queued"] },
  { key: "board.working", statuses: ["dispatching", "running", "idle"] },
  { key: "board.review", statuses: ["review", "waiting", "blocked"] },
]

const STAGES = ["board.ready", "board.working", "board.review", "board.done"]

const STATUS_COLOR: Record<string, string> = {
  ready: "var(--color-textMuted, rgba(127,127,127,0.9))",
  queued: "var(--color-textMuted, rgba(127,127,127,0.9))",
  working: "var(--color-boardWorking, #3b82f6)",
  dispatching: "var(--color-boardWorking, #3b82f6)",
  running: "var(--color-boardWorking, #3b82f6)",
  idle: "var(--color-boardWorking, #3b82f6)",
  review: "var(--color-boardReview, #f59e0b)",
  waiting: "var(--color-boardReview, #f59e0b)",
  blocked: "var(--color-boardReview, #f59e0b)",
  done: "var(--color-boardDone, #22c55e)",
  failed: "var(--color-boardFailed, #ef4444)",
  cancelled: "var(--color-boardFailed, #ef4444)",
  stalled: "var(--color-boardFailed, #ef4444)",
}

const AUTO_REFRESH_MS = 5000

const shortId = (id?: string) => (id ? id.replace(/^ses_/, "").slice(0, 8) : "?")
const isDone = (status?: string) => ["done", "failed", "cancelled", "stalled"].includes(status ?? "")
const taskSession = (task: BoardTask) => task.session_id ?? task.session

const stageOf = (status?: string) => {
  const s = status ?? ""
  if (isDone(s)) return 3
  if (["review", "waiting", "blocked"].includes(s)) return 2
  if (["ready", "queued"].includes(s)) return 0
  return 1
}

const glyphOf = (status?: string) => {
  const s = status ?? ""
  if (isDone(s)) return "✓"
  if (["review", "waiting", "blocked"].includes(s)) return "◐"
  if (["ready", "queued"].includes(s)) return "○"
  return "●"
}

const colorOf = (status?: string) => STATUS_COLOR[status ?? ""] ?? "var(--color-textMuted, rgba(127,127,127,0.9))"

const sessionColor = (session: ChildSession) => {
  const outcome = (session.outcome ?? "").toLowerCase()
  if (session.busy) return "#3b82f6"
  if (["failed", "error", "cancelled"].includes(outcome)) return "#ef4444"
  if (["succeeded", "done"].includes(outcome)) return "#22c55e"
  return "gray"
}

const asText = (value?: string[] | string) => (Array.isArray(value) ? value.join(", ") : value ?? "")

const worktreeText = (value: BoardTask["worktree"]) =>
  typeof value === "string" ? value : value ? value.path ?? value.branch ?? value.id ?? "" : ""

const timeOf = (task: BoardTask) => task.ended_at ?? task.updated_at ?? task.created_at ?? 0

const matchesTask = (message: BoardMessage, task: BoardTask) => {
  const sid = taskSession(task)
  return Boolean(
    (message.body ?? "").includes(task.id) ||
      (sid && (message.from === sid || message.to === sid)),
  )
}

const hoverable = (props: { border?: boolean; preserveBottom?: boolean; background?: boolean }) => {
  const setBorder = (el: HTMLElement, color: string) => {
    if (props.preserveBottom) {
      el.style.borderTopColor = color
      el.style.borderLeftColor = color
      el.style.borderRightColor = color
    } else {
      el.style.borderColor = color
    }
  }
  return {
    onMouseEnter: (e: MouseEvent) => {
      const el = e.currentTarget as HTMLElement
      if (props.border) setBorder(el, "rgba(127,127,127,0.65)")
      if (props.background) el.style.background = "rgba(127,127,127,0.12)"
    },
    onMouseLeave: (e: MouseEvent) => {
      const el = e.currentTarget as HTMLElement
      if (props.border) setBorder(el, "rgba(127,127,127,0.25)")
      if (props.background) el.style.background = "transparent"
    },
  }
}

const cardStyle = {
  display: "flex",
  "flex-direction": "column",
  gap: "2px",
  padding: "4px 6px",
  border: "1px solid rgba(127,127,127,0.25)",
  "border-radius": "5px",
  background: "var(--color-boardCard, rgba(127,127,127,0.06))",
  cursor: "pointer",
  "min-width": "120px",
} as const

function Card(props: { task: BoardTask; onSelect: () => void }) {
  return (
    <div
      style={{ ...cardStyle, "border-bottom": `2px solid ${colorOf(props.task.status)}` }}
      title={props.task.title || props.task.id}
      onClick={() => props.onSelect()}
      {...hoverable({ border: true, preserveBottom: true })}
    >
      <span style={{ display: "flex", "align-items": "center", gap: "4px", "min-width": 0 }}>
        <span style={{ "font-size": "13px", "font-weight": 600, overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap" }}>
          {props.task.title || props.task.id}
        </span>
      </span>
      <span style={{ display: "flex", "align-items": "center", gap: "4px", "font-size": "11px", opacity: 0.65, "min-width": 0 }}>
        <span style={{ overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap" }}>
          {props.task.agent ? `${props.task.agent} · ` : ""}
          {shortId(props.task.id)}
          {props.task.attempts ? ` · ${props.task.attempts}` : ""}
        </span>
      </span>
    </div>
  )
}

function StageTrack(props: { status?: string; t(key: string): string }) {
  const current = () => stageOf(props.status)
  return (
    <div style={{ display: "flex", "align-items": "center", gap: "4px", "font-size": "11px", "white-space": "nowrap" }}>
      <For each={STAGES}>
        {(key, index) => (
          <>
            <Show when={index() > 0}>
              <span style={{ opacity: 0.3 }}>›</span>
            </Show>
            <span
              style={{
                opacity: index() === current() ? 1 : 0.35,
                "font-weight": index() === current() ? 700 : 400,
                color: index() === current() ? colorOf(props.status) : "inherit",
              }}
            >
              {props.t(key)}
            </span>
          </>
        )}
      </For>
    </div>
  )
}

function Detail(props: { label: string; value?: string }) {
  return (
    <Show when={props.value !== undefined && props.value !== ""}>
      <div style={{ display: "flex", gap: "8px", "align-items": "baseline" }}>
        <span style={{ opacity: 0.55, "min-width": "92px", "flex-shrink": 0, "font-size": "11px" }}>{props.label}</span>
        <span style={{ "white-space": "pre-wrap", "word-break": "break-word" }}>{props.value}</span>
      </div>
    </Show>
  )
}

function MessageRow(props: { message: BoardMessage; onSelect: () => void }) {
  const msg = () => props.message
  return (
    <div
      style={{
        display: "flex",
        "flex-direction": "column",
        gap: "1px",
        padding: "4px 6px",
        border: "1px solid rgba(127,127,127,0.2)",
        "border-radius": "5px",
        cursor: "pointer",
      }}
      onClick={() => props.onSelect()}
      {...hoverable({ background: true })}
    >
      <div style={{ opacity: 0.6, "font-size": "11px", overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap" }}>
        {msg().type ?? "INFO"} · {shortId(msg().from)} › {msg().to === "ALL" ? "ALL" : shortId(msg().to)}
        {msg().ts ? ` · ${new Date(msg().ts as number).toLocaleTimeString()}` : ""}
      </div>
      <div
        style={{
          "font-size": "12px",
          overflow: "hidden",
          display: "-webkit-box",
          "-webkit-line-clamp": "2",
          "-webkit-box-orient": "vertical",
          "word-break": "break-word",
        }}
      >
        {msg().body ?? ""}
      </div>
    </div>
  )
}

function Popup(props: {
  selected: Selected
  messages: BoardMessage[]
  t(key: string): string
  openSession(sessionID: string): void
  onClose: () => void
}) {
  const related = (task: BoardTask) => props.messages.filter((m) => matchesTask(m, task)).slice(-10)
  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        display: "flex",
        "align-items": "center",
        "justify-content": "center",
        "background-color": "rgba(0,0,0,0.45)",
        "z-index": 20,
        padding: "16px",
      }}
      onClick={() => props.onClose()}
    >
      <div
        style={{
          "max-width": "640px",
          "max-height": "85%",
          overflow: "auto",
          "background-color": "var(--color-background, #1e1e1e)",
          color: "var(--color-text, inherit)",
          border: "1px solid rgba(127,127,127,0.5)",
          "border-radius": "8px",
          "box-shadow": "0 8px 24px rgba(0,0,0,0.4)",
          padding: "14px",
          display: "flex",
          "flex-direction": "column",
          gap: "6px",
          "font-size": "12px",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", "align-items": "flex-start", "justify-content": "space-between", gap: "12px" }}>
          <strong style={{ "font-size": "13px" }}>
            {props.selected.kind === "task"
              ? props.selected.task.title || props.selected.task.id
              : `${props.selected.message.type ?? "INFO"} · #${props.selected.message.seq ?? "?"}`}
          </strong>
          <button type="button" onClick={() => props.onClose()} style={{ ...buttonStyle, "flex-shrink": 0 }}>
            {props.t("board.close")}
          </button>
        </div>

        <Show when={props.selected.kind === "task" ? props.selected.task : undefined}>
          {(task) => (
            <>
              <Detail label="title" value={task().title} />
              <Detail label="status" value={task().status} />
              <Detail label="id" value={task().id} />
              <Detail label="agent" value={task().agent} />
              <Show
                when={taskSession(task())}
                fallback={<Detail label="session_id" value={taskSession(task())} />}
              >
                {(sid) => (
                  <div style={{ display: "flex", gap: "8px", "align-items": "baseline" }}>
                    <span style={{ opacity: 0.55, "min-width": "92px", "flex-shrink": 0, "font-size": "11px" }}>session_id</span>
                    <button type="button" style={linkStyle} onClick={() => props.openSession(sid())}>
                      {sid()}
                    </button>
                  </div>
                )}
              </Show>
              <Detail label="worktree" value={worktreeText(task().worktree)} />
              <Detail label="attempts" value={task().attempts === undefined ? "" : String(task().attempts)} />
              <Detail label="deps" value={asText(task().deps)} />
              <Detail label="files_touched" value={asText(task().files_touched)} />
              <Detail label="evidence" value={task().evidence} />
              <Detail label="last_verdict" value={task().last_verdict} />
              <div style={{ "margin-top": "6px", opacity: 0.6, "font-size": "11px" }}>{props.t("board.messages")}</div>
              <Show when={related(task()).length === 0}>
                <div style={{ opacity: 0.45 }}>{props.t("board.nomessages")}</div>
              </Show>
              <div style={{ display: "flex", "flex-direction": "column", gap: "4px" }}>
                <For each={related(task())}>{(message) => <MessageRow message={message} onSelect={() => {}} />}</For>
              </div>
            </>
          )}
        </Show>

        <Show when={props.selected.kind === "message" ? props.selected.message : undefined}>
          {(message) => (
            <>
              <Detail label="seq" value={message().seq === undefined ? "" : String(message().seq)} />
              <Detail label="id" value={message().id} />
              <Detail label="from" value={message().from} />
              <Detail label="to" value={message().to} />
              <Detail label="type" value={message().type} />
              <Detail label="timestamp" value={message().ts ? new Date(message().ts as number).toLocaleString() : ""} />
              <div style={{ "margin-top": "4px", "white-space": "pre-wrap", "word-break": "break-word" }}>{message().body ?? ""}</div>
            </>
          )}
        </Show>
      </div>
    </div>
  )
}

export function BoardPanel(props: BoardPanelProps) {
  const [data, setData] = createSignal<BoardData>({ tasks: [], messages: [] })
  const [error, setError] = createSignal<string>()
  const [sessions, setSessions] = createSignal<ChildSession[]>([])
  const [sessionsError, setSessionsError] = createSignal<string>()
  const [view, setView] = createSignal<View>("columns")
  const [selected, setSelected] = createSignal<Selected>()
  const [limit, setLimit] = createSignal(50)
  let currentID = ""

  const loadSessions = async () => {
    try {
      const value = (await props.session.server.client.session.list({ parentID: props.session.id })) as
        | { data?: ChildSession[] }
        | ChildSession[]
        | undefined
      const list = Array.isArray(value) ? value : value?.data
      setSessions(Array.isArray(list) ? list : [])
      setSessionsError(undefined)
    } catch (cause) {
      setSessions([])
      setSessionsError(cause instanceof Error ? cause.message : String(cause))
    }
  }

  const refresh = async (id = props.session.id, silent = false) => {
    if (id === props.session.id) void loadSessions()
    if (!silent) setError(undefined)
    try {
      const value = await props.snapshot(id)
      if (id !== props.session.id) return
      const next = (value ?? {}) as Partial<BoardData>
      setData({
        root: next.root,
        tasks: Array.isArray(next.tasks) ? next.tasks : [],
        messages: Array.isArray(next.messages) ? next.messages : [],
      })
    } catch (cause) {
      if (id !== props.session.id) return
      setData({ tasks: [], messages: [] })
      if (!silent) setError(cause instanceof Error ? cause.message : String(cause))
    }
  }

  onMount(() => {
    currentID = props.session.id
    void refresh(currentID)
    if (typeof document === "undefined") return
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void refresh(props.session.id, true)
    }, AUTO_REFRESH_MS)
    onCleanup(() => clearInterval(timer))
  })

  // Session id is read reactively: the same tab can be re-pointed at another session.
  createEffect(
    on(
      () => props.session.id,
      (id) => {
        if (id === currentID) return
        currentID = id
        void refresh(id)
      },
    ),
  )

  const tasks = () => data().tasks
  const doneCount = () => tasks().filter((task) => isDone(task.status)).length
  const column = (statuses: string[]) => tasks().filter((task) => statuses.includes(task.status ?? ""))
  const pipeline = () => tasks().slice(0, limit())
  const doneTasks = () =>
    tasks()
      .filter((task) => isDone(task.status))
      .sort((a, b) => timeOf(b) - timeOf(a))
      .slice(0, 50)

  const messages = () => data().messages

  return (
    <div
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Escape") setSelected(undefined)
      }}
      style={{
        position: "relative",
        height: "100%",
        "min-height": 0,
        display: "flex",
        "flex-direction": "column",
        overflow: "hidden",
        "font-size": "12px",
      }}
    >
      <header
        style={{
          display: "flex",
          "align-items": "center",
          gap: "6px",
          padding: "6px 10px",
          "border-bottom": "1px solid rgba(127,127,127,0.2)",
          "flex-shrink": 0,
        }}
      >
        <strong style={{ "font-size": "13px" }}>{props.t("title")}</strong>
        <Show when={data().root}>
          <span style={{ "font-size": "11px", opacity: 0.55, overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap", "max-width": "120px" }}>
            {data().root}
          </span>
        </Show>
        <span
          title={props.session.id}
          style={{ "font-size": "11px", opacity: 0.45, "flex-shrink": 0 }}
        >
          {shortId(props.session.id)}
        </span>
        <div style={{ flex: 1 }} />
        <button
          type="button"
          onClick={() => setView("columns")}
          style={{ ...buttonStyle, "font-weight": view() === "columns" ? 700 : 400, opacity: view() === "columns" ? 1 : 0.6 }}
        >
          {"Columns"}
        </button>
        <button
          type="button"
          onClick={() => setView("pipeline")}
          style={{ ...buttonStyle, "font-weight": view() === "pipeline" ? 700 : 400, opacity: view() === "pipeline" ? 1 : 0.6 }}
        >
          {"Pipeline"}
        </button>
      </header>

      <Show when={error()}>
        <div style={{ padding: "4px 10px", color: "var(--color-danger, #c0392b)", "flex-shrink": 0 }}>
          {props.t("board.error")}: {error()}
        </div>
      </Show>

      <section
        style={{
          flex: "3 1 0",
          "min-height": 0,
          display: "flex",
          "flex-direction": "column",
          "border-bottom": "1px solid rgba(127,127,127,0.2)",
        }}
      >
        <Show when={view() === "columns"}>
          <div style={{ flex: 1, "min-height": 0, display: "flex", gap: "8px", "overflow-x": "auto", "overflow-y": "auto", padding: "6px 10px 8px" }}>
            <For each={COLUMNS}>
              {(col) => (
                <div style={{ display: "flex", "flex-direction": "column", gap: "4px", "min-width": "130px", "flex": "1 0 130px" }}>
                  <div
                    style={{
                      position: "sticky",
                      top: 0,
                      "z-index": 1,
                      "font-size": "11px",
                      opacity: 0.65,
                      background: "var(--color-background, #1e1e1e)",
                      padding: "2px 0",
                    }}
                  >
                    {props.t(col.key)} ({column(col.statuses).length})
                  </div>
                  <For each={column(col.statuses)}>
                    {(task) => <Card task={task} onSelect={() => setSelected({ kind: "task", task })} />}
                  </For>
                </div>
              )}
            </For>
          </div>
          <Show when={tasks().length === 0}>
            <div style={{ padding: "0 10px 6px", opacity: 0.45 }}>{props.t("board.notasks")}</div>
          </Show>
        </Show>

        <Show when={view() === "pipeline"}>
          <div style={{ flex: 1, "min-height": 0, "overflow-y": "auto", padding: "6px 10px 8px" }}>
            <div
              style={{
                display: "flex",
                gap: "8px",
                "font-size": "11px",
                opacity: 0.5,
                "padding-bottom": "2px",
                position: "sticky",
                top: 0,
                background: "var(--color-background, #1e1e1e)",
              }}
            >
              <span style={{ flex: "2 1 0", "min-width": 0 }}>{props.t("board.tasks")}</span>
              <span style={{ flex: "1 1 0", "min-width": 0 }}>{"Agent"}</span>
              <span style={{ flex: "2 1 0", "min-width": 0 }}>{"Stage"}</span>
            </div>
            <For each={pipeline()}>
              {(task) => (
                <div
                  style={{
                    display: "flex",
                    gap: "8px",
                    padding: "3px 6px",
                    cursor: "pointer",
                    "align-items": "center",
                  }}
                  onClick={() => setSelected({ kind: "task", task })}
                  {...hoverable({ background: true })}
                >
                  <span style={{ flex: "2 1 0", "min-width": 0, overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap" }}>
                    {task.title || task.id}
                    <span style={{ opacity: 0.5, "font-size": "11px" }}> · {shortId(task.id)}</span>
                  </span>
                  <span style={{ flex: "1 1 0", "min-width": 0, overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap", opacity: 0.7 }}>
                    {task.agent ?? ""}
                  </span>
                  <span style={{ flex: "2 1 0", "min-width": 0 }}>
                    <StageTrack status={task.status} t={props.t} />
                  </span>
                </div>
              )}
            </For>
            <Show when={tasks().length === 0}>
              <div style={{ opacity: 0.45, padding: "4px 6px" }}>{props.t("board.notasks")}</div>
            </Show>
            <Show when={tasks().length > limit()}>
              <button type="button" onClick={() => setLimit(limit() + 50)} style={{ ...buttonStyle, "margin-top": "6px" }}>
                {"Load older"}
              </button>
            </Show>
          </div>
        </Show>

        <Show when={view() === "done"}>
          <div style={{ flex: 1, "min-height": 0, "overflow-y": "auto", padding: "6px 10px 8px", display: "flex", "flex-direction": "column", gap: "4px" }}>
            <div style={{ display: "flex", "align-items": "center", gap: "8px", position: "sticky", top: 0, background: "var(--color-background, #1e1e1e)", padding: "2px 0" }}>
              <strong style={{ "font-size": "12px" }}>{`Done (${doneCount()})`}</strong>
            </div>
            <Show when={doneTasks().length === 0}>
              <div style={{ opacity: 0.45 }}>{props.t("board.notasks")}</div>
            </Show>
            <For each={doneTasks()}>
              {(task) => <Card task={task} onSelect={() => setSelected({ kind: "task", task })} />}
            </For>
          </div>
        </Show>
        <Show when={view() !== "pipeline"}>
          <div style={{ "flex-shrink": 0, display: "flex", "justify-content": "center", padding: "6px 10px" }}>
            <button
              type="button"
              onClick={() => setView(view() === "done" ? "columns" : "done")}
              style={{
                border: "1px solid rgba(127,127,127,0.28)",
                "border-radius": "6px",
                background: "transparent",
                padding: "2px 8px",
                opacity: view() === "done" ? 0.9 : 0.55,
                "font-size": "11px",
                color: "inherit",
                cursor: "pointer",
              }}
            >
              {view() === "done" ? "Back to board" : `Done (${doneCount()})`}
            </button>
          </div>
        </Show>
      </section>

      <Show when={sessions().length > 0}>
        <section
          style={{
            "flex-shrink": 0,
            "border-bottom": "1px solid rgba(127,127,127,0.2)",
            display: "flex",
            "flex-direction": "column",
            "max-height": "140px",
            "min-height": 0,
          }}
        >
          <div style={{ padding: "4px 10px 2px", opacity: 0.6 }}>{`Sessions (${sessions().length})`}</div>
          <Show when={sessionsError()}>
            <div style={{ padding: "0 10px 4px", "font-size": "11px", color: "var(--color-danger, #c0392b)" }}>{sessionsError()}</div>
          </Show>
          <div style={{ flex: 1, "min-height": 0, overflow: "auto", display: "flex", "flex-direction": "column", gap: "2px", padding: "0 10px 6px" }}>
            <For each={sessions()}>
              {(child) => (
                <div
                  style={{ display: "flex", "align-items": "center", gap: "6px", padding: "2px 4px", cursor: "pointer", "min-width": 0 }}
                  onClick={() => props.openSession(child.id)}
                  {...hoverable({ background: true })}
                >
                  <span style={{ width: "7px", height: "7px", "border-radius": "50%", "flex-shrink": 0, background: sessionColor(child) }} />
                  <span style={{ flex: "2 1 0", "min-width": 0, overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap" }}>
                    {child.title || shortId(child.id)}
                  </span>
                  <span style={{ flex: "1 1 0", "min-width": 0, overflow: "hidden", "text-overflow": "ellipsis", "white-space": "nowrap", opacity: 0.7 }}>
                    {child.agent ?? ""}
                  </span>
                  <span style={{ "font-size": "11px", opacity: 0.45, "flex-shrink": 0 }}>{shortId(child.id)}</span>
                </div>
              )}
            </For>
          </div>
        </section>
      </Show>

      <section style={{ flex: "2 1 0", "min-height": 0, display: "flex", "flex-direction": "column" }}>
        <div style={{ display: "flex", "align-items": "center", gap: "4px", padding: "4px 10px 2px", "flex-shrink": 0 }}>
          <span style={{ opacity: 0.6, "margin-right": "4px" }}>{`${props.t("board.messages")} (${data().messages.length})`}</span>
        </div>
        <div style={{ flex: 1, "min-height": 0, overflow: "auto", display: "flex", "flex-direction": "column", gap: "4px", padding: "0 10px 8px" }}>
          <Show when={messages().length === 0}>
            <div style={{ opacity: 0.45 }}>{props.t("board.nomessages")}</div>
          </Show>
          <For each={messages()}>
            {(message) => <MessageRow message={message} onSelect={() => setSelected({ kind: "message", message })} />}
          </For>
        </div>
      </section>

      <Show when={selected()}>
        {(sel) => (
          <Popup
            selected={sel()}
            messages={data().messages}
            t={props.t}
            openSession={props.openSession}
            onClose={() => setSelected(undefined)}
          />
        )}
      </Show>
    </div>
  )
}
