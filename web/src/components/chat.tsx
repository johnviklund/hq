// The chat timeline for one issue's conductor runs or one live chat, after shadcn-ui/chatbot-template's messages and
// input; the issue's composer answers conductor's stops.
import * as React from "react"

import { A2uiCard } from "@/components/a2ui-card"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { Markdown } from "@/components/markdown"
import { Textarea } from "@/components/ui/textarea"
import { isYes, openT3, post, threadPath } from "@/lib/api"
import { apply, empty, follow, type Item, type Timeline } from "@/lib/timeline"
import { cn } from "@/lib/utils"
import { ArrowDownIcon, ArrowUpIcon, BotIcon, CheckIcon, ChevronRightIcon, CircleAlertIcon, ExternalLinkIcon, LoaderIcon, WrenchIcon } from "lucide-react"

/** The timeline at a server path: an issue's `threadPath(id)` or a chat's `chatPath(id)`. */
export function useTimeline(path: string): Timeline {
  const [timeline, setTimeline] = React.useState<Timeline>(empty)
  React.useEffect(() => {
    const abort = new AbortController()
    follow(path, abort.signal, () => setTimeline(empty), (e) => setTimeline((t) => apply(t, e)))
    return () => abort.abort()
  }, [path])
  return timeline
}

/** Where a timeline's cards belong: an issue's thread or a live chat. */
export type Scope = { thread: string } | { chat: string }

/** One message. Only a live chat's assistant replies render Markdown: the human's words and conductor's stop text
 * keep their literal syntax and line breaks. */
function Message({ role, text, markdown }: { role: string; text: string; markdown: boolean }) {
  if (role === "user") {
    return (
      <div data-role="user" className="flex justify-end">
        <div className="max-w-[80%] rounded-2xl bg-primary px-3 py-2 text-sm whitespace-pre-wrap text-primary-foreground">{text}</div>
      </div>
    )
  }
  return (
    <div data-role="assistant" className="flex gap-3">
      <div className="flex size-8 shrink-0 items-center justify-center rounded-full ring-1 ring-border">
        <BotIcon className="size-4" />
      </div>
      {markdown ? (
        <div className="min-w-0 flex-1 pt-1 text-sm">
          <Markdown text={text} />
        </div>
      ) : (
        <div className="min-w-0 flex-1 pt-1 text-sm whitespace-pre-wrap break-words">{text}</div>
      )}
    </div>
  )
}

function ToolLine({ name, status }: { name: string; status: string }) {
  return (
    <>
      <WrenchIcon className="size-3 shrink-0 text-muted-foreground" />
      <span className="truncate">{name}</span>
      <span className="ml-auto shrink-0 text-muted-foreground">{status}</span>
    </>
  )
}

function Entry({ scope, item }: { scope: Scope; item: Item }) {
  switch (item.kind) {
    case "card":
      return <A2uiCard {...scope} content={item.content} />
    case "run":
      // A chat's turn opens with the human's message, so only conductor's runs get a divider.
      return "thread" in scope ? <div data-kind="run" className="border-t pt-2 text-center text-xs text-muted-foreground">conductor run</div> : null
    case "tool":
      return (
        <div data-kind="tool" className="flex items-center gap-2 rounded-lg border bg-card px-3 py-1.5 text-xs">
          <ToolLine name={item.name} status={item.status} />
        </div>
      )
    case "message":
      return <Message role={item.role} text={item.text} markdown={"chat" in scope} />
    case "note":
      return <p className="text-xs text-muted-foreground">{item.text}</p>
    case "notice":
      return (
        <div data-kind="notice" role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm">
          <CircleAlertIcon className="size-4 shrink-0 text-amber-600" />
          <span className="min-w-0 flex-1">{item.text}</span>
          {item.url && (
            <Button variant="outline" size="sm" onClick={() => openT3(item.url)}>
              <ExternalLinkIcon /> Open in T3 Code
            </Button>
          )}
        </div>
      )
    case "step":
      return (
        <div data-kind="step" data-step={item.name} className="rounded-lg border bg-card px-3 py-2 text-sm">
          <div className="flex items-center gap-2">
            {item.done ? <CheckIcon className="size-4 text-emerald-600" /> : <LoaderIcon className="size-4 animate-spin" />}
            <span className="font-medium">{item.name}</span>
            <span className="truncate text-xs text-muted-foreground">{item.detail}</span>
          </div>
          {item.tools.length > 0 && (
            <ul className="mt-2 space-y-1 border-l pl-3">
              {item.tools.map((tool) => (
                <li key={tool.id} data-kind="tool" className="flex items-center gap-2 text-xs">
                  <ToolLine name={tool.name} status={tool.status} />
                </li>
              ))}
            </ul>
          )}
        </div>
      )
  }
}

export function Composer({ id, timeline }: { id: string; timeline: Timeline }) {
  const [answer, setAnswer] = React.useState("")
  const [reason, setReason] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const [sending, setSending] = React.useState(false)
  const waiting = timeline.status === "waiting" && !timeline.running
  const needsReason = answer.trim() !== "" && !isYes(answer)
  const ready = waiting && answer.trim() !== "" && (!needsReason || reason.trim() !== "") && !sending

  const send = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    if (needsReason && !reason.trim()) {
      setError("Any answer but yes needs a reason.")
      return
    }
    setSending(true)
    try {
      await post(`${threadPath(id)}/answer`, { answer: answer.trim(), reason: reason.trim() })
      setAnswer("")
      setReason("")
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSending(false)
    }
  }

  return (
    <form onSubmit={send} className="mx-auto w-full max-w-3xl space-y-2 p-3 md:p-4" aria-label="Answer">
      {needsReason && (
        <Input aria-label="Reason" placeholder="Why? Recorded with your answer" value={reason} onChange={(e) => setReason(e.target.value)} />
      )}
      <div className="relative">
        <Textarea
          aria-label="Your answer"
          placeholder={waiting ? (timeline.waitPoint ? "Type yes to approve, or another answer with a reason" : "Your reply to the builder") : "conductor is not waiting for you"}
          disabled={!waiting}
          value={answer}
          onChange={(e) => setAnswer(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
          className="min-h-20 resize-none pr-12"
        />
        <Button type="submit" size="icon" aria-label="Send answer" disabled={!ready} className="absolute right-2 bottom-2 rounded-full">
          <ArrowUpIcon />
        </Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </form>
  )
}

function isActivity(item: Item): boolean {
  if (item.kind === "tool" || item.kind === "note") return true
  return item.kind === "card" && item.content.kind === "permission" && item.content.state !== "waiting"
}

type Segment = { kind: "item"; item: Item } | { kind: "activity"; id: string; items: Item[] }

function groupItems(items: Item[]): Segment[] {
  const out: Segment[] = []
  for (const item of items) {
    if (isActivity(item)) {
      const prev = out[out.length - 1]
      if (prev && prev.kind === "activity") prev.items.push(item)
      else out.push({ kind: "activity", id: `${item.kind}-${item.id}`, items: [item] })
    } else {
      out.push({ kind: "item", item })
    }
  }
  return out
}

function ActivityGroup({ scope, items }: { scope: Scope; items: Item[] }) {
  const tools = items.filter((i): i is Extract<Item, { kind: "tool" }> => i.kind === "tool")
  const approvals = items.filter((i) => i.kind === "note" || i.kind === "card").length
  const runningTool = [...tools].reverse().find((t) => t.status === "running")
  const parts: string[] = []
  if (tools.length > 0) parts.push(`${tools.length} tool call${tools.length === 1 ? "" : "s"}`)
  if (approvals > 0) parts.push(`${approvals} approval${approvals === 1 ? "" : "s"}`)
  const summary = runningTool
    ? `Running ${runningTool.name} · ${parts.join(" · ")}`
    : parts.join(" · ") || `${items.length} updates`
  return (
    <Collapsible data-testid="activity-group" className="group/activity rounded-lg border bg-muted/30 text-xs">
      <CollapsibleTrigger asChild>
        <button
          type="button"
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-muted-foreground hover:text-foreground"
        >
          <ChevronRightIcon className="size-3.5 shrink-0 transition-transform duration-150 group-data-[state=open]/activity:rotate-90" />
          {runningTool ? (
            <LoaderIcon className="size-3.5 shrink-0 animate-spin text-foreground" />
          ) : (
            <CheckIcon className="size-3.5 shrink-0 text-emerald-600" />
          )}
          <span className="truncate">{summary}</span>
        </button>
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-1.5 border-t px-3 py-2">
        {items.map((item) => (
          <Entry key={`${item.kind}-${item.id}`} scope={scope} item={item} />
        ))}
      </CollapsibleContent>
    </Collapsible>
  )
}

function RunningIndicator({ timeline }: { timeline: Timeline }) {
  if (!timeline.running) return null
  const waitingPerm = timeline.items.some((i) => i.kind === "card" && i.content.kind === "permission" && i.content.state === "waiting")
  const runningTool = [...timeline.items].reverse().find((i): i is Extract<Item, { kind: "tool" }> => i.kind === "tool" && i.status === "running")
  if (waitingPerm) {
    return (
      <div data-testid="thinking-indicator" className="flex items-center gap-2 text-xs text-amber-600">
        <CircleAlertIcon className="size-4 shrink-0" />
        <span>Waiting for your permission decision…</span>
      </div>
    )
  }
  return (
    <div data-testid="thinking-indicator" className="flex items-center gap-2 text-xs text-muted-foreground">
      <LoaderIcon className="size-4 shrink-0 animate-spin" />
      <span className="truncate">{runningTool ? `Running ${runningTool.name}…` : "Thinking…"}</span>
    </div>
  )
}

export function Chat({ scope, timeline, empty, children }: { scope: Scope; timeline: Timeline; empty: string; children: React.ReactNode }) {
  const scrollRef = React.useRef<HTMLDivElement>(null)
  const contentRef = React.useRef<HTMLDivElement>(null)
  const pinnedRef = React.useRef(true)
  const [scrolledUp, setScrolledUp] = React.useState(false)

  const scrollToBottom = React.useCallback((smooth = false) => {
    const el = scrollRef.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" })
  }, [])

  const onScroll = React.useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80
    pinnedRef.current = nearBottom
    setScrolledUp(!nearBottom)
  }, [])

  React.useEffect(() => {
    if (pinnedRef.current) scrollToBottom()
  }, [timeline, scrollToBottom])

  React.useEffect(() => {
    const target = contentRef.current
    if (!target || typeof ResizeObserver === "undefined") return
    const observer = new ResizeObserver(() => {
      if (pinnedRef.current) scrollToBottom()
    })
    observer.observe(target)
    return () => observer.disconnect()
  }, [scrollToBottom])

  // In an issue's session a conductor stop arrives as its raw text, then the card drawn from it. The card carries the
  // question, its options and the way to answer here, so the raw text (Markdown marks, CLI hints) stays out of view.
  const isThread = "thread" in scope
  const segments = React.useMemo(() => {
    const items =
      isThread
        ? timeline.items.filter((item, i) => !(item.kind === "message" && item.role !== "user" && timeline.items[i + 1]?.kind === "card"))
        : timeline.items
    return groupItems(items)
  }, [timeline.items, isThread])

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto" data-testid="timeline">
        <div ref={contentRef} className="mx-auto flex max-w-3xl flex-col gap-4 p-3 md:p-4">
          {timeline.items.length === 0 && !timeline.running && <p className="text-sm text-muted-foreground">{empty}</p>}
          {segments.map((seg) =>
            seg.kind === "activity" ? (
              <ActivityGroup key={`act-${seg.id}`} scope={scope} items={seg.items} />
            ) : (
              <Entry key={`${seg.item.kind}-${seg.item.id}`} scope={scope} item={seg.item} />
            ),
          )}
          <RunningIndicator timeline={timeline} />
        </div>
      </div>
      {scrolledUp && (
        <Button
          type="button"
          size="sm"
          variant="secondary"
          onClick={() => {
            pinnedRef.current = true
            setScrolledUp(false)
            scrollToBottom(true)
          }}
          className="absolute right-4 bottom-24 z-10 rounded-full shadow-md"
        >
          <ArrowDownIcon className="size-3.5" /> Latest
        </Button>
      )}
      <div className={cn("border-t bg-background")}>{children}</div>
    </div>
  )
}
