// One issue's or live chat's timeline, from its AG-UI event stream: history first, then live events.
import { runHttpRequest, transformHttpEventStream, verifyEvents } from "@ag-ui/client"
import { EventType, type BaseEvent } from "@ag-ui/core"

import { under } from "@/lib/api"

export type Tool = { id: string; name: string; status: string }
export type Item =
  | { kind: "run"; id: string }
  | { kind: "step"; id: string; name: string; detail: string; done: boolean; tools: Tool[] }
  | { kind: "message"; id: string; role: string; text: string }
  | { kind: "note"; id: string; text: string }
  | { kind: "notice"; id: string; text: string; url: string }
  | { kind: "tool"; id: string; name: string; status: string }
  | { kind: "card"; id: string; content: { state: string; kind: string; messages: unknown[] } }

export type Timeline = {
  items: Item[]
  running: boolean
  status: string
  question: string | null
  waitPoint: boolean
  connected: boolean
  notFound: boolean
}

export const empty: Timeline = {
  items: [],
  running: false,
  status: "new",
  question: null,
  waitPoint: false,
  connected: false,
  notFound: false,
}

type Any = BaseEvent & Record<string, any>

function lastStep(items: Item[]) {
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i]
    if (item.kind === "step") return item
    if (item.kind === "run") return undefined
  }
  return undefined
}

/** The timeline after one event. Mutates a copy, so React sees a new object. */
export function apply(prev: Timeline, e: Any): Timeline {
  const t: Timeline = { ...prev, items: prev.items.map((i) => (i.kind === "step" ? { ...i, tools: [...i.tools] } : { ...i })) }
  const step = lastStep(t.items)
  switch (e.type) {
    case EventType.RUN_STARTED:
      t.items.push({ kind: "run", id: e.runId })
      Object.assign(t, { running: true, status: "running", question: null, waitPoint: false })
      break
    case EventType.STEP_STARTED:
      t.items.push({ kind: "step", id: `${t.items.length}`, name: e.stepName, detail: "", done: false, tools: [] })
      break
    case EventType.STEP_FINISHED:
      if (step) step.done = true
      break
    case EventType.TOOL_CALL_START:
      // conductor's tool calls belong to its step; a live chat has no steps, so its calls stand in the timeline.
      if (step) step.tools.push({ id: e.toolCallId, name: e.toolCallName, status: "running" })
      else t.items.push({ kind: "tool", id: e.toolCallId, name: e.toolCallName, status: "running" })
      break
    case EventType.TOOL_CALL_END:
    case EventType.TOOL_CALL_RESULT: {
      const tool = step
        ? step.tools.find((x) => x.id === e.toolCallId)
        : (t.items.find((x) => x.kind === "tool" && x.id === e.toolCallId) as Tool | undefined)
      if (tool) tool.status = e.type === EventType.TOOL_CALL_RESULT ? String(e.content) : tool.status === "running" ? "done" : tool.status
      break
    }
    case EventType.TEXT_MESSAGE_START:
      t.items.push({ kind: "message", id: e.messageId, role: e.role ?? "assistant", text: "" })
      break
    case EventType.TEXT_MESSAGE_CONTENT: {
      const msg = t.items.find((i) => i.kind === "message" && i.id === e.messageId)
      if (msg && msg.kind === "message") msg.text += e.delta
      break
    }
    case EventType.CUSTOM:
      if (e.name === "hq.step" && step) {
        const v = e.value ?? {}
        step.detail = [v.cli, v.model, v.effort].filter(Boolean).join(" · ")
      } else if (e.name === "conductor.permission") {
        t.items.push({ kind: "note", id: `${t.items.length}`, text: `Permission ${e.value?.decision ?? ""}: ${e.value?.option_id ?? ""}` })
      } else if (e.name === "chat.permission") {
        t.items.push({ kind: "note", id: `${t.items.length}`, text: `Auto-allowed (${e.value?.mode ?? "auto"}): ${e.value?.title ?? "tool"}` })
      } else if (e.name === "t3.waiting") {
        t.items.push({ kind: "notice", id: `${t.items.length}`, text: String(e.value?.text ?? ""), url: String(e.value?.url ?? "") })
        if (t.running) t.status = "waiting"
      } else if (e.name === "t3.resumed") {
        if (t.running && t.status === "waiting") t.status = "running"
      } else if (e.name === "conductor.cancel") {
        t.items.push({ kind: "note", id: `${t.items.length}`, text: "Cancelling: conductor got SIGTERM" })
      }
      break
    case EventType.ACTIVITY_SNAPSHOT: {
      if (e.activityType !== "a2ui-surface") break
      // A later snapshot of the same card replaces it where it stands: the server settles answered cards this way.
      const i = t.items.findIndex((x) => x.kind === "card" && x.id === e.messageId)
      const card = { kind: "card" as const, id: e.messageId, content: e.content }
      if (i >= 0) t.items[i] = card
      else t.items.push(card)
      if (t.running && e.content?.kind === "permission") {
        const anyWaiting = t.items.some(
          (x) => x.kind === "card" && x.content.kind === "permission" && x.content.state === "waiting",
        )
        t.status = anyWaiting ? "waiting" : "running"
      }
      break
    }
    case EventType.RUN_FINISHED: {
      const r = e.result ?? {}
      Object.assign(t, { running: false, status: r.status ?? "finished", question: r.question ?? null, waitPoint: !!r.wait_point })
      break
    }
    case EventType.RUN_ERROR:
      Object.assign(t, { running: false, status: e.metadata?.status ?? "failed", question: null, waitPoint: false })
      break
  }
  return t
}

/** Follow a thread's or chat's events until `signal` aborts. Stops on HTTP 404 via `onNotFound`; reconnects after 1.5 s
 * on network errors, 5xx responses and closed streams, calling `onReset` when each 200 stream opens to replay history. */
export function follow(
  path: string,
  signal: AbortSignal,
  onReset: () => void,
  onEvent: (e: Any) => void,
  onNotFound?: () => void,
) {
  let timer: ReturnType<typeof setTimeout> | null = null
  let activeSub: { unsubscribe(): void } | null = null
  const retry = () => {
    if (signal.aborted) return
    timer = setTimeout(connect, 1500)
  }
  signal.addEventListener(
    "abort",
    () => {
      if (timer !== null) clearTimeout(timer)
      activeSub?.unsubscribe()
    },
    { once: true },
  )
  const connect = async () => {
    if (signal.aborted) return
    let res: Response
    try {
      res = await fetch(under(path, "events"), { signal })
    } catch {
      retry()
      return
    }
    if (signal.aborted) return
    if (res.status === 404) {
      onNotFound?.()
      return
    }
    if (!res.ok) {
      retry()
      return
    }
    onReset()
    activeSub = transformHttpEventStream(runHttpRequest(() => Promise.resolve(res)))
      .pipe(verifyEvents())
      .subscribe({
        next: (e) => onEvent(e as Any),
        // The server stopped or restarted: reconnect, and the history replays from conductor's log.
        error: () => retry(),
        complete: () => retry(),
      })
  }
  void connect()
}
