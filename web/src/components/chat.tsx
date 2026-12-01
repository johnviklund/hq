// The chat timeline for one issue's conductor runs or one live chat, after shadcn-ui/chatbot-template's messages and
// input; the issue's composer answers conductor's stops.
import * as React from "react"

import { A2uiCard } from "@/components/a2ui-card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { isYes, post, threadPath } from "@/lib/api"
import { apply, empty, follow, type Item, type Timeline } from "@/lib/timeline"
import { cn } from "@/lib/utils"
import { ArrowUpIcon, BotIcon, CheckIcon, LoaderIcon, WrenchIcon } from "lucide-react"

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

function Message({ role, text }: { role: string; text: string }) {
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
      <div className="min-w-0 flex-1 pt-1 text-sm whitespace-pre-wrap break-words">{text}</div>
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
      return <Message role={item.role} text={item.text} />
    case "note":
      return <p className="text-xs text-muted-foreground">{item.text}</p>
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

export function Chat({ scope, timeline, empty, children }: { scope: Scope; timeline: Timeline; empty: string; children: React.ReactNode }) {
  const end = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    end.current?.scrollIntoView({ block: "end" })
  }, [timeline.items.length])
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto" data-testid="timeline">
        <div className="mx-auto flex max-w-3xl flex-col gap-4 p-3 md:p-4">
          {timeline.items.length === 0 && <p className="text-sm text-muted-foreground">{empty}</p>}
          {timeline.items.map((item) => (
            <Entry key={`${item.kind}-${item.id}`} scope={scope} item={item} />
          ))}
          <div ref={end} />
        </div>
      </div>
      <div className={cn("border-t bg-background")}>{children}</div>
    </div>
  )
}
