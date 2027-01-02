// The chat timeline for one issue's conductor runs or one live chat, after shadcn-ui/chatbot-template's messages and
// input; the issue's composer answers conductor's stops.
import * as React from "react"

import { A2uiCard } from "@/components/a2ui-card"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Markdown } from "@/components/markdown"
import { Textarea } from "@/components/ui/textarea"
import { isYes, openT3, post, threadPath, under, type ChatBackend } from "@/lib/api"
import { apply, empty, follow, type Item, type Timeline } from "@/lib/timeline"
import { cn } from "@/lib/utils"
import { ArrowDownIcon, ArrowUpIcon, CheckIcon, ChevronRightIcon, CircleAlertIcon, CircleXIcon, ExternalLinkIcon, LoaderIcon, WrenchIcon } from "lucide-react"

/** The timeline at a server path: an issue's `threadPath(id)` or a chat's `chatPath(id)`. */
export function useTimeline(path: string): Timeline {
  const [timeline, setTimeline] = React.useState<Timeline>(empty)
  React.useEffect(() => {
    setTimeline(empty)
    const abort = new AbortController()
    follow(
      path,
      abort.signal,
      () => setTimeline({ ...empty, connected: true }),
      (e) => setTimeline((t) => apply(t, e)),
      () => setTimeline({ ...empty, notFound: true }),
    )
    return () => abort.abort()
  }, [path])
  return timeline
}

/** An issue's timeline and server path, which names the factory the thread is `known` to be in. Otherwise the server picks
 * it, and when it answers 404, as for a repo that another organization's factory also connects, the path names `factory`. */
export function useThread(id: string, known?: string | null, factory = known): { path: string; timeline: Timeline } {
  const [named, setNamed] = React.useState(known ?? undefined)
  const path = threadPath(id, named)
  const timeline = useTimeline(path)
  const retry = timeline.notFound && !!factory && factory !== named
  React.useEffect(() => {
    if (retry) setNamed(factory)
  }, [retry, factory])
  return { path, timeline: retry ? empty : timeline }
}

/** Shown when `/events` returns HTTP 404: stops retrying, hides the composer and links back to Home and Activity. */
export function SessionNotFound({
  kind,
  id,
  backend,
  onOpen,
}: {
  kind: "chat" | "thread"
  id?: string
  backend?: ChatBackend
  onOpen: (id: string) => void
}) {
  const description =
    kind === "thread"
      ? `No connected factory has ${id ?? "this issue"}. Check the link or open a factory from Home.`
      : backend?.backend === "off" && id?.startsWith("chat_74333a") // the id of a T3 Code thread: "t3:" in hex
        ? backend.notice
        : backend?.backend === "t3"
          ? "This session was not found in T3 Code, or it does not belong to a factory on this server."
          : backend?.backend === "acp"
            ? "This session was not found. Direct ACP sessions live only while hq web runs."
            : "This session was not found."
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center p-4 md:p-6">
      <Empty className="max-w-md flex-none border p-8" data-testid="not-found">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <CircleAlertIcon />
          </EmptyMedia>
          <EmptyTitle>Session not found</EmptyTitle>
          <EmptyDescription>{description}</EmptyDescription>
        </EmptyHeader>
        <EmptyContent className="max-w-md">
          <div className="flex flex-wrap justify-center gap-2">
            <Button size="sm" onClick={() => onOpen("new")}>
              Home
            </Button>
            <Button size="sm" variant="outline" onClick={() => onOpen("activity")}>
              Activity
            </Button>
          </div>
        </EmptyContent>
      </Empty>
    </div>
  )
}

/** Where a timeline's cards belong: an issue's thread, by its server path, or a live chat, by its id. */
export type Scope = { thread: string } | { chat: string }

/** One message. Only a live chat's assistant replies render Markdown: the human's words and conductor's stop text
 * keep their literal syntax and line breaks. */
function Message({ role, text, markdown }: { role: string; text: string; markdown: boolean }) {
  if (role === "user") {
    return (
      <div data-role="user" className="mt-2 rounded-lg bg-muted px-3.5 py-2.5 text-sm whitespace-pre-wrap break-words first:mt-0">
        {text}
      </div>
    )
  }
  return markdown ? (
    <div data-role="assistant" className="min-w-0 text-sm">
      <Markdown text={text} />
    </div>
  ) : (
    <div data-role="assistant" className="min-w-0 text-sm whitespace-pre-wrap break-words">
      {text}
    </div>
  )
}

/** A tool call's result reads as finished, failed, still running, or as the text the tool returned. */
function toolState(status: string): "ok" | "failed" | "stopped" | "running" | "other" {
  const s = status.trim().toLowerCase()
  if (s === "running" || s === "pending" || s === "in_progress") return "running"
  if (s === "cancelled" || s === "canceled" || s === "interrupted") return "stopped"
  if (/^(fail|error)/.test(s)) return "failed"
  if (s === "completed" || s === "done" || s === "") return "ok"
  return "other"
}

const failedCount = (tools: { status: string }[]) => tools.filter((t) => toolState(t.status) === "failed").length

/** A finished group or step: a red mark and "· N failed" when a call failed, otherwise a muted check. */
function DoneMark({ failed, className }: { failed: number; className?: string }) {
  return failed > 0 ? (
    <CircleXIcon aria-hidden className={cn("shrink-0 text-destructive", className)} />
  ) : (
    <CheckIcon aria-hidden className={cn("shrink-0 text-muted-foreground", className)} />
  )
}

function ToolLine({ name, status }: { name: string; status: string }) {
  const state = toolState(status)
  return (
    <>
      {state === "running" ? (
        <LoaderIcon aria-hidden className="size-3 shrink-0 animate-spin text-muted-foreground" />
      ) : state === "failed" ? (
        <CircleXIcon aria-hidden className="size-3 shrink-0 text-destructive" />
      ) : (
        <WrenchIcon aria-hidden className="size-3 shrink-0 text-muted-foreground/70" />
      )}
      <span className={cn("min-w-0 truncate", state === "failed" && "text-destructive")} title={name}>
        {name}
      </span>
      {state === "ok" ? (
        <span className="sr-only">{status || "done"}</span>
      ) : (
        <span
          className={cn("ml-auto max-w-[40%] shrink-0 truncate", state === "failed" ? "font-medium text-destructive" : "text-muted-foreground")}
          title={status}
        >
          {status}
        </span>
      )}
    </>
  )
}

export function StepCard({ item }: { item: Extract<Item, { kind: "step" }> }) {
  return (
    <div data-kind="step" data-step={item.name} className="rounded-lg border bg-card px-3 py-2 text-sm">
      <div className="flex items-center gap-2">
        {item.done ? <DoneMark failed={failedCount(item.tools)} className="size-4" /> : <LoaderIcon className="size-4 animate-spin" />}
        <span className="font-medium">{item.name}</span>
        <span className="min-w-0 truncate text-xs text-muted-foreground">{item.detail}</span>
        {failedCount(item.tools) > 0 && (
          <span className="ml-auto shrink-0 text-xs font-medium text-destructive">{failedCount(item.tools)} failed</span>
        )}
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

function Entry({ scope, item }: { scope: Scope; item: Item }) {
  switch (item.kind) {
    case "card":
      return <A2uiCard {...scope} content={item.content} />
    case "run":
      // A chat's turn opens with the human's message, so only conductor's runs get a divider.
      return "thread" in scope ? <div data-kind="run" className="border-t pt-2 text-center text-xs text-muted-foreground">conductor run</div> : null
    case "tool":
      return (
        <div data-kind="tool" className="flex items-center gap-2 py-0.5 text-xs">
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
      return <StepCard item={item} />
  }
}

export function Composer({ path, timeline }: { path: string; timeline: Timeline }) {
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
      await post(under(path, "answer"), { answer: answer.trim(), reason: reason.trim() })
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
  const failed = failedCount(tools)
  const runningTool = [...tools].reverse().find((t) => toolState(t.status) === "running")
  const parts: string[] = []
  if (tools.length > 0) parts.push(`${tools.length} tool call${tools.length === 1 ? "" : "s"}`)
  if (approvals > 0) parts.push(`${approvals} approval${approvals === 1 ? "" : "s"}`)
  const summary = runningTool
    ? `Running ${runningTool.name} · ${parts.join(" · ")}`
    : parts.join(" · ") || `${items.length} updates`
  return (
    <Collapsible data-testid="activity-group" defaultOpen={failed > 0} className="group/activity text-xs">
      <CollapsibleTrigger asChild>
        <button
          type="button"
          className="-mx-2 flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-left text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          <ChevronRightIcon aria-hidden className="size-3.5 shrink-0 transition-transform duration-150 group-data-[state=open]/activity:rotate-90" />
          {runningTool ? (
            <LoaderIcon aria-hidden className="size-3.5 shrink-0 animate-spin text-foreground" />
          ) : (
            <DoneMark failed={failed} className="size-3.5" />
          )}
          <span className="truncate">{summary}</span>
          {failed > 0 && <span className="shrink-0 font-medium text-destructive">· {failed} failed</span>}
        </button>
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-1 ml-[0.4rem] space-y-0.5 border-l pl-4">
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
  if (waitingPerm || timeline.status === "waiting") {
    return (
      <div data-testid="thinking-indicator" className="flex items-center gap-2 text-xs text-amber-600">
        <CircleAlertIcon className="size-4 shrink-0" />
        <span>{waitingPerm ? "Waiting for your permission decision…" : "Waiting for your response in T3 Code…"}</span>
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

export function Chat({
  scope,
  timeline,
  empty,
  inlineFooter,
  children,
}: {
  scope: Scope
  timeline: Timeline
  empty: string
  inlineFooter?: React.ReactNode
  children: React.ReactNode
}) {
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
      <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable_both-edges] [scrollbar-color:var(--border)_transparent] [scrollbar-width:thin]" data-testid="timeline">
        <div ref={contentRef} className="mx-auto flex max-w-3xl flex-col gap-4 px-3 pt-4 pb-6 md:px-4 md:pt-6">
          {timeline.items.length === 0 && !timeline.running && !inlineFooter && <p className="text-sm text-muted-foreground">{empty}</p>}
          {segments.map((seg) =>
            seg.kind === "activity" ? (
              <ActivityGroup key={`act-${seg.id}`} scope={scope} items={seg.items} />
            ) : (
              <Entry key={`${seg.item.kind}-${seg.item.id}`} scope={scope} item={seg.item} />
            ),
          )}
          {inlineFooter}
          <RunningIndicator timeline={timeline} />
        </div>
      </div>
      <div className="relative bg-background pt-2">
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
            className="absolute bottom-full left-1/2 z-10 mb-1 -translate-x-1/2 rounded-full shadow-md"
          >
            <ArrowDownIcon className="size-3.5" /> Latest
          </Button>
        )}
        {children}
      </div>
    </div>
  )
}
