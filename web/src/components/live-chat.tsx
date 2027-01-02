// Sessions with a local factory's conductor: the composer every session shares, and an open session.
import * as React from "react"

import { Chat, SessionNotFound, StepCard, useThread, useTimeline } from "@/components/chat"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from "@/components/ui/input-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { chatPath, closeChat, formatBackend, formatSeat, openT3, post, STATUS_WORD, stopHeadline, type ChatBackend, type ChatSummary, type Factory, type PermissionMode, type ThreadSummary } from "@/lib/api"
import type { Item } from "@/lib/timeline"
import { cn } from "@/lib/utils"
import { ArrowUpIcon, CheckIcon, CircleAlertIcon, CircleXIcon, ExternalLinkIcon, LoaderIcon, ShieldCheckIcon, SquareIcon, TerminalIcon, XIcon } from "lucide-react"

export const PERMISSION_LABELS: Record<PermissionMode, string> = {
  ask: "Ask each time",
  "auto-read": "Auto-allow reads",
  auto: "Auto-allow all",
}

export function PermissionSelect({
  value,
  onChange,
  disabled,
  compact,
  label = "Permissions",
  testId = "permission-select",
  className,
  id,
  describedBy,
}: {
  value: PermissionMode
  onChange: (mode: PermissionMode) => void
  disabled?: boolean
  compact?: boolean
  label?: string
  testId?: string
  className?: string
  /** For a visible label's htmlFor, and the help that describes the choice. */
  id?: string
  describedBy?: string
}) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v as PermissionMode)} disabled={disabled}>
      <SelectTrigger
        id={id}
        aria-label={label}
        aria-describedby={describedBy}
        data-testid={testId}
        className={cn(compact ? "h-8 w-auto min-w-36 text-xs" : "min-w-44", className)}
      >
        <ShieldCheckIcon className="mr-1.5 size-3.5 shrink-0 text-muted-foreground" />
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {(Object.entries(PERMISSION_LABELS) as [PermissionMode, string][]).map(([mode, label]) => (
          <SelectItem key={mode} value={mode}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

/** The session composer: a textarea with its bar under it. Enter sends, Shift+Enter makes a new line. `toolbar`
 * fills the bar's left side, such as Home's factory and permission pickers. */
export function SessionComposer({
  disabled,
  placeholder,
  onSend,
  toolbar,
  hint,
  autoFocus,
  className,
}: {
  disabled: boolean
  placeholder: string
  onSend: (text: string) => Promise<void>
  toolbar?: React.ReactNode
  hint?: React.ReactNode
  autoFocus?: boolean
  className?: string
}) {
  const [text, setText] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const [sending, setSending] = React.useState(false)
  const send = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!text.trim() || disabled || sending) return
    setError(null)
    setSending(true)
    try {
      await onSend(text.trim())
      setText("")
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSending(false)
    }
  }
  return (
    <form onSubmit={send} className={cn("w-full space-y-2", className)} aria-label="Message">
      <InputGroup className="rounded-xl bg-background shadow-xs has-disabled:bg-background has-disabled:opacity-100 has-[textarea:disabled]:bg-muted/40">
        <InputGroupTextarea
          aria-label="Your message"
          placeholder={placeholder}
          disabled={disabled}
          value={text}
          autoFocus={autoFocus}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
          className="max-h-60 min-h-16 px-3.5 pt-3 text-sm md:text-sm"
        />
        <InputGroupAddon align="block-end" className="gap-1 px-2 pb-2">
          {toolbar}
          <div className="ml-auto flex min-w-0 items-center gap-2">
            {hint && <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">{hint}</span>}
            <InputGroupButton
              type="submit"
              variant="default"
              size="icon-sm"
              aria-label="Send message"
              disabled={disabled || sending || !text.trim()}
              className="rounded-full"
            >
              {sending ? <LoaderIcon className="animate-spin" /> : <ArrowUpIcon />}
            </InputGroupButton>
          </div>
        </InputGroupAddon>
      </InputGroup>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </form>
  )
}

function Header({ children }: { children: React.ReactNode }) {
  return (
    <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
      <SidebarTrigger className="-ml-1" />
      <Separator orientation="vertical" className="mr-2 data-vertical:h-4 data-vertical:self-center" />
      {children}
    </header>
  )
}

/** Live steps and tool calls from an external `hq conduct` run executing for this T3-backed chat. */
function LiveConductorProgress({
  runId,
  factory,
  onOpen,
  onStatus,
}: {
  runId: string
  factory?: string
  onOpen: (id: string) => void
  onStatus: () => void
}) {
  const { timeline: runTimeline } = useThread(runId, null, factory)
  React.useEffect(() => {
    onStatus()
  }, [runTimeline.status, onStatus])
  const latestSteps = React.useMemo(() => {
    let start = 0
    for (let i = runTimeline.items.length - 1; i >= 0; i--) {
      if (runTimeline.items[i].kind === "run") {
        start = i + 1
        break
      }
    }
    return runTimeline.items
      .slice(start)
      .filter((item): item is Extract<Item, { kind: "step" }> => item.kind === "step")
  }, [runTimeline.items])
  if (runTimeline.notFound) return null
  const statusWord = STATUS_WORD[runTimeline.status] ?? runTimeline.status
  const waitingHint = !runTimeline.running && runTimeline.status === "waiting" ? stopHeadline(runTimeline.question) : ""
  return (
    <section
      aria-label={`Conductor progress for ${runId}`}
      data-testid="live-conductor-progress"
      data-run-id={runId}
      data-status={runTimeline.status}
      className="rounded-lg border bg-card/60 px-3 py-2.5 text-sm"
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {runTimeline.running ? (
          <LoaderIcon aria-hidden className="size-3.5 shrink-0 animate-spin text-muted-foreground" />
        ) : runTimeline.status === "finished" ? (
          <CheckIcon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
        ) : runTimeline.status === "waiting" ? (
          <CircleAlertIcon aria-hidden className="size-3.5 shrink-0 text-amber-600" />
        ) : runTimeline.status === "failed" ? (
          <CircleXIcon aria-hidden className="size-3.5 shrink-0 text-destructive" />
        ) : (
          <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-muted-foreground/50" />
        )}
        <span className="font-medium">Conductor</span>
        <span className="min-w-0 truncate text-xs text-muted-foreground">{runId}</span>
        <span data-testid="live-conductor-status" className="text-xs text-muted-foreground">
          · {statusWord}
        </span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="ml-auto h-6 px-2 text-xs"
          onClick={() => onOpen(runId)}
        >
          <TerminalIcon className="size-3" /> Open run
        </Button>
      </div>
      {latestSteps.length > 0 ? (
        <div className="mt-2 space-y-2">
          {latestSteps.map((step) => (
            <StepCard key={step.id} item={step} />
          ))}
        </div>
      ) : runTimeline.running ? (
        <p className="mt-2 text-xs text-muted-foreground">Starting conductor step…</p>
      ) : null}
      {waitingHint && (
        <p className="mt-2 truncate text-xs text-muted-foreground" title={waitingHint}>
          {waitingHint}
        </p>
      )}
    </section>
  )
}

/** An open session: its timeline, model info, live permission switcher, Cancel while a turn runs, Close between turns,
 * and the next message, which opens a closed session again. */
export function LiveChat({
  id,
  summary,
  factory,
  factories,
  threads,
  backend,
  linkedRun,
  onStatus,
  onOpen,
  onPermissionsChange,
  closeError,
}: {
  id: string
  summary?: ChatSummary
  factory?: Factory
  factories?: Factory[]
  threads?: ThreadSummary[]
  backend?: ChatBackend
  linkedRun?: ThreadSummary
  onStatus: () => void
  onOpen: (id: string) => void
  onPermissionsChange: (mode: PermissionMode) => void
  /** Why a Close from the sidebar failed. */
  closeError?: string | null
}) {
  const timeline = useTimeline(chatPath(id))
  const [fetched, setFetched] = React.useState<ChatSummary | null>(null)
  React.useEffect(() => {
    onStatus()
  }, [timeline.status, timeline.connected, onStatus])
  // Load header metadata and linked_sessions directly from GET /api/chats/<id> so sessions outside /api/state's
  // recent cap still show real metadata and header links to a linked conductor run.
  React.useEffect(() => {
    if (timeline.notFound) return
    const abort = new AbortController()
    fetch(chatPath(id), { cache: "no-store", signal: abort.signal })
      .then((res) => (res.ok ? (res.json() as Promise<ChatSummary>) : null))
      .then((data) => {
        if (!abort.signal.aborted && data) setFetched(data)
      })
      .catch(() => {})
    return () => abort.abort()
  }, [id, summary?.issue, timeline.status, timeline.connected, timeline.notFound])
  const effective = summary ?? fetched ?? undefined
  const t3ThreadId = effective?.t3?.threadId ?? null
  const matchedLiveRun = React.useMemo(() => {
    if (effective?.backend !== "t3") return null
    const all = (threads ?? []).filter((t) => t.factory === effective.factory)
    if (t3ThreadId) {
      const byThread = all.find((t) => t.active && t.t3_thread_id === t3ThreadId)
      if (byThread) return byThread
    }
    if (effective.issue) {
      const byIssue = all.find((t) => t.active && t.id === effective.issue)
      if (byIssue) return byIssue
    }
    if (fetched?.conductor_run?.active) return fetched.conductor_run
    return null
  }, [effective?.backend, effective?.issue, effective?.factory, t3ThreadId, threads, fetched?.conductor_run])
  const [pinnedRunId, setPinnedRunId] = React.useState<string | null>(null)
  React.useEffect(() => {
    if (matchedLiveRun?.id) setPinnedRunId(matchedLiveRun.id)
  }, [matchedLiveRun?.id])
  const fetchedRun = fetched?.linked_sessions?.find((s) => s.kind === "run")
  const linkedRunId = linkedRun?.id ?? fetchedRun?.id ?? pinnedRunId ?? null
  const effectiveFactory = factory ?? factories?.find((f) => f.id === effective?.factory)
  const [error, setError] = React.useState<string | null>(closeError ?? null)
  React.useEffect(() => {
    if (closeError) setError(closeError)
  }, [closeError])
  const [perm, setPerm] = React.useState<PermissionMode>(effective?.permissions ?? "auto")
  React.useEffect(() => {
    if (effective?.permissions) setPerm(effective.permissions)
  }, [effective?.permissions])
  const seatText = formatSeat(effective?.seat ?? effectiveFactory?.seat)
  const cancel = async () => {
    setError(null)
    try {
      const updated = await post<ChatSummary>(`${chatPath(id)}/cancel`, {})
      setFetched(updated)
      onStatus()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const close = async () => {
    setError(null)
    try {
      const updated = await closeChat(id)
      setFetched(updated)
      onStatus()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const closed = effective?.status === "closed"
  const changePermissions = async (mode: PermissionMode) => {
    setError(null)
    setPerm(mode)
    onPermissionsChange(mode)
    try {
      const updated = await post<ChatSummary>(`${chatPath(id)}/permissions`, { mode })
      setFetched(updated)
      onStatus()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const t3 = effective?.backend === "t3"
  return (
    <>
      <Header>
        <Breadcrumb className="min-w-0 flex-1">
          <BreadcrumbList className="flex-nowrap">
            <BreadcrumbItem className="hidden shrink-0 md:inline-flex">{effectiveFactory?.name ?? effective?.factory ?? "Session"}</BreadcrumbItem>
            <BreadcrumbSeparator className="hidden md:block" />
            <BreadcrumbItem className="min-w-0">
              <BreadcrumbPage className="truncate" title={effective?.title}>
                {effective?.title ?? "Session"}
              </BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        {!timeline.notFound && (
          <>
            <SessionStatus status={closed && !timeline.running ? "closed" : timeline.status} running={timeline.running} />
            <div className="flex shrink-0 items-center gap-2">
              {linkedRunId && (
                <Button
                  variant="outline"
                  size="sm"
                  data-testid="switch-session"
                  aria-label="Open conductor run"
                  title={`Open conductor run ${linkedRunId}`}
                  onClick={() => onOpen(linkedRunId)}
                >
                  <TerminalIcon /> <span className="hidden sm:inline">Conductor run</span>
                </Button>
              )}
              {effective?.t3?.url && (
                <Button variant="outline" size="sm" data-testid="open-in-t3" aria-label="Open in T3 Code" title={effective.t3.url} onClick={() => openT3(effective.t3!.url!)}>
                  <ExternalLinkIcon /> <span className="hidden sm:inline">Open in T3 Code</span>
                </Button>
              )}
              {timeline.running && (
                <Button variant="outline" size="sm" onClick={cancel}>
                  <SquareIcon /> Cancel
                </Button>
              )}
              {effective?.status === "idle" && !timeline.running && (
                <Button variant="outline" size="sm" data-testid="close-chat" aria-label="Close session" title="Close session: it leaves Active sessions, and a new message opens it again" onClick={close}>
                  <XIcon /> <span className="hidden sm:inline">Close</span>
                </Button>
              )}
            </div>
          </>
        )}
      </Header>
      {timeline.notFound ? (
        <SessionNotFound kind="chat" id={id} backend={backend} onOpen={onOpen} />
      ) : (
        <Chat
          scope={{ chat: id }}
          timeline={timeline}
          empty={effective ? "Starting the conductor…" : "Loading the session…"}
          inlineFooter={pinnedRunId ? <LiveConductorProgress runId={pinnedRunId} factory={summary?.factory} onOpen={onOpen} onStatus={onStatus} /> : undefined}
        >
          <SessionComposer
            className="mx-auto max-w-3xl px-3 pb-3 md:px-4 md:pb-4"
            disabled={timeline.running || !effective}
            placeholder={timeline.running ? "The conductor is answering" : closed ? "A new message opens this session again" : "Your next message"}
            onSend={async (text) => {
              const updated = await post<ChatSummary>(`${chatPath(id)}/messages`, { text })
              setFetched(updated)
              onStatus()
            }}
            toolbar={
              effective && (
                <>
                  <PermissionSelect
                    value={perm}
                    onChange={changePermissions}
                    compact
                    className="min-w-0 border-0 bg-transparent shadow-none hover:bg-muted dark:bg-transparent"
                  />
                  {t3 && (
                    <span data-testid="chat-backend" title={formatBackend(backend)} className="shrink-0 px-1 text-xs text-muted-foreground">
                      T3 Code
                    </span>
                  )}
                </>
              )
            }
            hint={seatText && <span data-testid="chat-seat" title={seatText}>{seatText}</span>}
          />
          {error && (
            <p role="alert" className="mx-auto max-w-3xl px-3 pb-3 text-sm text-destructive md:px-4">
              {error}
            </p>
          )}
        </Chat>
      )}
    </>
  )
}

const STATUS_TONE: Record<string, string> = {
  idle: "bg-muted-foreground/50",
  waiting: "bg-amber-500",
  failed: "bg-destructive",
  cancelled: "bg-muted-foreground/50",
  new: "bg-muted-foreground/50",
}

/** Where the session stands, as a dot and a word. A turn in flight spins unless it waits on you. */
function SessionStatus({ status, running }: { status: string; running: boolean }) {
  return (
    <span data-testid="status" role="status" className="flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
      {running && status !== "waiting" ? (
        <LoaderIcon aria-hidden className="size-3 animate-spin" />
      ) : (
        <span aria-hidden className={cn("size-1.5 rounded-full", STATUS_TONE[status] ?? "bg-muted-foreground/50")} />
      )}
      {status}
    </span>
  )
}
