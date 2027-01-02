// Inbox: everything that waits on a person, as a triage split view. The list groups it by what is asked of you
// (Answer a waiting session, Decide an escalated issue, Review) and the pane beside it works on the picked item:
// a session's timeline and answer composer, or an issue's facts and actions.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { Chat, Composer, useThread, useTimeline } from "@/components/chat"
import { SessionComposer } from "@/components/live-chat"
import { ReviewStateBadge, ReviewStateWarnings } from "@/components/review-state-badge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Item, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Kbd } from "@/components/ui/kbd"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { useIsMobile } from "@/hooks/use-mobile"
import {
  chatPath,
  getJSON,
  matchReviewState,
  openT3,
  post,
  stopHeadline,
  waitingChats,
  waitingThreads,
  type ChatSummary,
  type FeedItem,
  type Inbox as InboxData,
  type ReviewStateItem,
  type ReviewStateList,
  type State,
  type ThreadSummary,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CircleCheckIcon,
  CircleDotIcon,
  ExternalLinkIcon,
  GitPullRequestIcon,
  MaximizeIcon,
  MessageSquareIcon,
  PlayIcon,
} from "lucide-react"
import { PageHeader, ReadAt, RefreshButton, useJSON, Warnings, type JSONState } from "./page"

export type InboxActions = {
  onOpen: (id: string) => void
  onStart: (target: string, factory?: string) => Promise<void>
  onSpec?: (target: string, factory?: string) => Promise<void>
}

type Row =
  | { key: string; group: Group; kind: "session"; session: ThreadSummary }
  | { key: string; group: Group; kind: "chat"; chat: ChatSummary }
  | { key: string; group: Group; kind: "item"; item: FeedItem }
type Group = "Answer" | "Decide" | "Review"
const GROUPS: Group[] = ["Answer", "Decide", "Review"]

const ref = (i: FeedItem) => (i.kind === "pr" ? `${i.repo} PR #${i.number}` : `${i.repo}#${i.number}`)
const issueRef = (i: FeedItem) => `${i.repo}#${i.number}`

/** The rows in list order. Waiting sessions come from the live state, so an answer moves on at once. */
function rows(state: State, data: InboxData | null): Row[] {
  const sessions: Row[] = waitingThreads(state).map((t) => ({
    key: `s:${t.id}`,
    group: "Answer",
    kind: "session",
    session: t,
  }))
  const chats: Row[] = waitingChats(state).map((c) => ({
    key: `c:${c.id}`,
    group: "Answer",
    kind: "chat",
    chat: c,
  }))
  const items: Row[] = (data?.items ?? []).map((i) => ({
    key: `i:${i.factory ?? ""}:${ref(i)}`,
    group: i.column === "Review" ? "Review" : "Decide",
    kind: "item",
    item: i,
  }))
  return [...sessions, ...chats, ...items].sort((a, b) => GROUPS.indexOf(a.group) - GROUPS.indexOf(b.group))
}

export function Inbox({
  state,
  mineInbox,
  actions,
  onStatus,
}: {
  state: State
  mineInbox: JSONState<InboxData>
  actions: InboxActions
  onStatus: () => void
}) {
  const [everyone, setEveryone] = React.useState(false)
  const everyoneInbox = useJSON<InboxData>("/api/inbox?everyone=1", { reloadOnFocus: true, enabled: everyone })
  const inbox = everyone ? everyoneInbox : mineInbox
  const [assessmentsByFactory, setAssessmentsByFactory] = React.useState<Record<string, ReviewStateItem[]>>({})
  const factoryIdsKey = React.useMemo(() => {
    const ids = new Set<string>()
    for (const item of inbox.data?.items ?? []) {
      if (item.factory) ids.add(item.factory)
    }
    return [...ids].sort().join(",")
  }, [inbox.data?.items])

  const loadAssessments = React.useCallback(
    async (force: boolean) => {
      const ids = factoryIdsKey ? factoryIdsKey.split(",") : []
      if (!ids.length) {
        setAssessmentsByFactory({})
        return
      }
      const entries = await Promise.all(
        ids.map(async (fid) => {
          try {
            const data = await getJSON<ReviewStateList>(`/api/factories/${fid}/review-state${force ? "?refresh=1" : ""}`)
            return [fid, data.items ?? []] as const
          } catch {
            return [fid, []] as const
          }
        }),
      )
      setAssessmentsByFactory(Object.fromEntries(entries))
    },
    [factoryIdsKey],
  )

  React.useEffect(() => {
    void loadAssessments(false)
  }, [loadAssessments])

  const assessmentFor = React.useCallback(
    (item: FeedItem): ReviewStateItem | null => {
      const listForFactory = item.factory ? assessmentsByFactory[item.factory] : undefined
      return listForFactory ? matchReviewState(item, listForFactory) : null
    },
    [assessmentsByFactory],
  )

  const refresh = () => {
    void loadAssessments(true)
    if (!everyone) {
      void mineInbox.reload(true)
      return
    }
    void everyoneInbox.reload(true).then(() => void mineInbox.reload(false))
  }
  const isMobile = useIsMobile()
  const list = React.useMemo(() => rows(state, inbox.data), [state, inbox.data])
  const [picked, setPicked] = React.useState<string | null>(null)
  // A picked session stays open after it leaves the list (an answered session runs on), until another is picked.
  // GitHub items drop out as soon as a refresh removes them so closed issues never keep stale actions.
  const [held, setHeld] = React.useState<Row | null>(null)
  const isLiveRow = (r: Row | null) => r?.kind === "session" || r?.kind === "chat"
  const current = list.find((r) => r.key === picked) ?? (isLiveRow(held) && held?.key === picked ? held : null)
  const pick = React.useCallback(
    (key: string | null) => {
      setPicked(key)
      const found = list.find((r) => r.key === key)
      setHeld(found && (found.kind === "session" || found.kind === "chat") ? found : null)
    },
    [list],
  )
  // On a wide screen the first item opens by itself; on a phone the list comes first.
  React.useEffect(() => {
    const phone = window.matchMedia("(max-width: 767px)").matches // read now: useIsMobile settles a render late
    if (!phone && !current && list.length) pick(list[0].key)
  }, [isMobile, current, list, pick])

  // J and K (or the arrow keys in the list) move through the inbox.
  const move = React.useCallback(
    (step: number) => {
      if (!list.length) return
      const at = list.findIndex((r) => r.key === picked)
      const next = list[Math.min(list.length - 1, Math.max(0, at === -1 ? 0 : at + step))]
      pick(next.key)
      document.querySelector<HTMLElement>(`[data-row="${CSS.escape(next.key)}"]`)?.focus({ preventScroll: false })
    },
    [list, picked, pick],
  )
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.metaKey || e.ctrlKey || e.altKey || t.closest("input, textarea, select, [contenteditable=true], [role=listbox]")) return
      if (e.key === "j") move(1)
      else if (e.key === "k") move(-1)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [move])

  // Once the open item has left the list (answered), Next opens the first item still waiting.
  const next = current && !list.some((r) => r.key === current.key) && list.length ? () => pick(list[0].key) : undefined
  const showPane = !isMobile || !!current
  const showList = !isMobile || !current
  const loading = !inbox.data && !inbox.error
  return (
    <>
      <PageHeader
        trail={["Inbox"]}
        actions={
          <>
            <Tabs value={everyone ? "everyone" : "mine"} onValueChange={(v) => setEveryone(v === "everyone")}>
              <TabsList data-testid="everyone-toggle">
                <TabsTrigger value="mine">Mine</TabsTrigger>
                <TabsTrigger value="everyone">Everyone</TabsTrigger>
              </TabsList>
            </Tabs>
            {!isMobile && <ReadAt at={inbox.data?.read_at} />}
            <RefreshButton loading={inbox.loading} onClick={refresh} />
          </>
        }
      />
      {isMobile && inbox.data?.read_at && (
        <div className="flex shrink-0 items-center justify-end border-b px-4 py-1.5">
          <ReadAt at={inbox.data.read_at} />
        </div>
      )}
      <div className="flex min-h-0 flex-1">
        {showList && (
          <nav aria-label="Inbox" className="flex w-full min-w-0 flex-col border-r md:w-72 md:shrink-0 lg:w-88">
            <div className="min-h-0 flex-1 overflow-y-auto" data-testid="inbox-list">
              {inbox.error && (
                <div className="p-3">
                  <Warnings title="Could not read GitHub" items={[inbox.error]} />
                </div>
              )}
              {inbox.data && inbox.data.errors.length > 0 && (
                <div className="p-3">
                  <Warnings title="Some of GitHub could not be read" items={inbox.data.errors} />
                </div>
              )}
              {GROUPS.map((g) => {
                const members = list.filter((r) => r.group === g)
                if (!members.length) return null
                return (
                  <section key={g} aria-labelledby={`inbox-${g}`}>
                    <h2
                      id={`inbox-${g}`}
                      className="sticky top-0 z-10 flex items-center gap-2 border-b bg-background px-4 py-2 text-xs font-medium text-muted-foreground"
                    >
                      {g}
                      <span className="tabular-nums">{members.length}</span>
                    </h2>
                    <ul className="divide-y">
                      {members.map((r) => (
                        <li key={r.key}>
                          <RowButton
                            row={r}
                            state={state}
                            assessment={r.kind === "item" ? assessmentFor(r.item) : null}
                            active={r.key === current?.key}
                            onPick={() => pick(r.key)}
                            onMove={move}
                          />
                        </li>
                      ))}
                    </ul>
                  </section>
                )
              })}
              {loading && <ListSkeleton />}
              {!loading && !list.length && (
                <Empty className="h-full" data-testid="empty">
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <CircleCheckIcon />
                    </EmptyMedia>
                    <EmptyTitle>Nothing waits on {everyone ? "anyone" : "you"}</EmptyTitle>
                    <EmptyDescription>
                      Sessions that stop for an answer, escalated issues and reviews land here.
                    </EmptyDescription>
                  </EmptyHeader>
                  {!everyone && (
                    <EmptyContent>
                      <Button variant="outline" size="sm" onClick={() => setEveryone(true)}>
                        See everyone's inbox
                      </Button>
                    </EmptyContent>
                  )}
                </Empty>
              )}
            </div>
            {list.length > 1 && (
              <p className="hidden shrink-0 items-center gap-1.5 border-t px-4 py-2 text-xs text-muted-foreground md:flex">
                <Kbd>J</Kbd>
                <Kbd>K</Kbd> to move
                {inbox.data?.person && !everyone && <span className="ml-auto truncate">Waiting on {inbox.data.person}</span>}
              </p>
            )}
          </nav>
        )}
        {showPane && (
          <section aria-label="Selected item" data-testid="inbox-pane" className="flex min-w-0 flex-1 flex-col">
            {isMobile && current && (
              <div className="flex shrink-0 items-center border-b px-2 py-1.5">
                <Button variant="ghost" size="sm" onClick={() => pick(null)}>
                  <ArrowLeftIcon /> Inbox
                </Button>
              </div>
            )}
            {current?.kind === "session" ? (
              <SessionPane key={current.key} session={current.session} state={state} onOpen={actions.onOpen} onStatus={onStatus} onNext={next} />
            ) : current?.kind === "chat" ? (
              <ChatPane key={current.key} chat={current.chat} state={state} onOpen={actions.onOpen} onStatus={onStatus} onNext={next} />
            ) : current?.kind === "item" ? (
              <ItemPane
                key={current.key}
                item={current.item}
                assessment={assessmentFor(current.item)}
                state={state}
                everyone={everyone}
                actions={actions}
              />
            ) : loading ? (
              <div className="space-y-3 p-6">
                <Skeleton className="h-4 w-1/4" />
                <Skeleton className="h-6 w-2/3" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            ) : list.length ? (
              <p className="m-auto text-sm text-muted-foreground">Pick an item to work on it.</p>
            ) : null}
          </section>
        )}
      </div>
    </>
  )
}

function factoryName(state: State, id: string | null | undefined) {
  return state.factories.find((f) => f.id === id)?.name ?? id ?? ""
}

function RowButton({
  row,
  state,
  assessment,
  active,
  onPick,
  onMove,
}: {
  row: Row
  state: State
  assessment: ReviewStateItem | null
  active: boolean
  onPick: () => void
  onMove: (step: number) => void
}) {
  const many = state.factories.length > 1
  const session = row.kind === "session" ? row.session : null
  const chat = row.kind === "chat" ? row.chat : null
  const item = row.kind === "item" ? row.item : null
  const title = session ? stopHeadline(session.question) : chat ? chat.question || chat.title : item!.title
  const meta = session
    ? [session.id, many && factoryName(state, session.factory)]
    : chat
      ? [chat.question ? chat.title : chat.issue, many && factoryName(state, chat.factory)]
      : [ref(item!), many && factoryName(state, item!.factory)]
  return (
    <Item
      asChild
      size="sm"
      className={cn(
        "rounded-none border-0 px-4 py-3 focus-visible:bg-muted/50 focus-visible:ring-inset hover:bg-muted/50",
        active && "bg-accent hover:bg-accent",
      )}
    >
      <button
        type="button"
        data-row={row.key}
        data-testid={item ? "item" : "waiting-session"}
        aria-current={active ? "true" : undefined}
        onClick={onPick}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault()
            onMove(e.key === "ArrowDown" ? 1 : -1)
          }
        }}
        className="text-left"
      >
        <ItemMedia variant="icon">
          {session ? (
            <StatusIcon status={session.status} />
          ) : chat ? (
            <StatusIcon status={chat.status} />
          ) : item!.kind === "pr" ? (
            <GitPullRequestIcon className="text-muted-foreground" />
          ) : (
            <CircleDotIcon className="text-muted-foreground" />
          )}
        </ItemMedia>
        <ItemContent className="min-w-0 gap-0.5">
          <ItemTitle className={cn("line-clamp-2 w-full", active ? "font-medium" : "font-normal")}>{title}</ItemTitle>
          <ItemDescription className="flex flex-wrap items-center gap-x-1.5 text-xs">
            {meta.filter(Boolean).map((m, i) => (
              <React.Fragment key={i}>
                {i > 0 && <span aria-hidden>·</span>}
                <span className={i === 0 && !chat ? "font-mono" : undefined}>{m}</span>
              </React.Fragment>
            ))}
            {item?.draft && (
              <Badge variant="outline" className="h-4 px-1 text-[10px] font-normal">
                Draft
              </Badge>
            )}
            {assessment && <ReviewStateBadge assessment={assessment} className="h-4 px-1 text-[10px]" />}
          </ItemDescription>
        </ItemContent>
      </button>
    </Item>
  )
}

function ListSkeleton() {
  return (
    <div className="divide-y">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex gap-3 px-4 py-3">
          <Skeleton className="size-4 rounded-full" />
          <div className="flex-1 space-y-1.5">
            <Skeleton className="h-3.5 w-4/5" />
            <Skeleton className="h-3 w-2/5" />
          </div>
        </div>
      ))}
    </div>
  )
}

/** A waiting session, worked on in place: its timeline with the stop card, and the answer composer. */
function SessionPane({
  session,
  state,
  onOpen,
  onStatus,
  onNext,
}: {
  session: ThreadSummary
  state: State
  onOpen: (id: string) => void
  onStatus: () => void
  onNext?: () => void
}) {
  const { path, timeline } = useThread(session.id, session.factory)
  React.useEffect(() => {
    onStatus()
  }, [timeline.status, onStatus])
  const live = state.threads.find((t) => t.id === session.id) ?? session
  return (
    <>
      <div className="flex shrink-0 items-center gap-2 border-b px-4 py-2.5">
        <span className="[&_svg]:size-4">
          <StatusIcon status={live.status} />
        </span>
        <span className="font-mono text-sm">{session.id}</span>
        {state.factories.length > 1 && (
          <Badge variant="outline" className="font-normal">
            {factoryName(state, session.factory)}
          </Badge>
        )}
        <span data-testid="status" className="text-sm text-muted-foreground">
          {(timeline.status || live.status) === "stale" ? "stopped" : timeline.status || live.status}
        </span>
        <div className="ml-auto flex items-center gap-1">
          <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => onOpen(session.id)}>
            <MaximizeIcon /> <span className="hidden sm:inline">Open session</span>
          </Button>
          {onNext && (
            <Button size="sm" data-testid="inbox-next" onClick={onNext}>
              Next <ArrowRightIcon />
            </Button>
          )}
        </div>
      </div>
      <Chat scope={{ thread: path }} timeline={timeline} empty="Loading the session…">
        <Composer path={path} timeline={timeline} />
      </Chat>
    </>
  )
}

/** A waiting live chat, worked on in place: answer a permission card or open it in T3 Code, then move on with Next. */
function ChatPane({
  chat,
  state,
  onOpen,
  onStatus,
  onNext,
}: {
  chat: ChatSummary
  state: State
  onOpen: (id: string) => void
  onStatus: () => void
  onNext?: () => void
}) {
  const timeline = useTimeline(chatPath(chat.id))
  React.useEffect(() => {
    onStatus()
  }, [timeline.status, onStatus])
  const live = state.chats.find((c) => c.id === chat.id) ?? chat
  const displayStatus = (live.status === "closed" && !timeline.running ? "closed" : timeline.status || live.status) as ChatSummary["status"]
  return (
    <>
      <div className="flex shrink-0 items-center gap-2 border-b px-4 py-2.5">
        <span className="[&_svg]:size-4">
          <StatusIcon status={displayStatus} />
        </span>
        <span className="min-w-0 truncate text-sm font-medium" title={live.title}>
          {live.title}
        </span>
        {state.factories.length > 1 && (
          <Badge variant="outline" className="shrink-0 font-normal">
            {factoryName(state, live.factory)}
          </Badge>
        )}
        <span data-testid="status" className="shrink-0 text-sm text-muted-foreground">
          {displayStatus}
        </span>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {live.t3?.url && (
            <Button variant="outline" size="sm" data-testid="open-in-t3" onClick={() => openT3(live.t3!.url!)}>
              <ExternalLinkIcon /> <span className="hidden sm:inline">Open in T3 Code</span>
            </Button>
          )}
          <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => onOpen(chat.id)}>
            <MaximizeIcon /> <span className="hidden sm:inline">Open session</span>
          </Button>
          {onNext && (
            <Button size="sm" data-testid="inbox-next" onClick={onNext}>
              Next <ArrowRightIcon />
            </Button>
          )}
        </div>
      </div>
      <Chat scope={{ chat: chat.id }} timeline={timeline} empty="Loading the session…">
        <SessionComposer
          className="mx-auto max-w-3xl px-3 pb-3 md:px-4 md:pb-4"
          disabled={timeline.running}
          placeholder={
            timeline.running
              ? displayStatus === "waiting"
                ? "Answer the permission card above or in T3 Code"
                : "The conductor is answering"
              : "Your next message"
          }
          onSend={async (text) => {
            await post(`${chatPath(chat.id)}/messages`, { text })
          }}
        />
      </Chat>
    </>
  )
}

/** An escalated issue or a review: why it waits, what is known, and what to do with it. */
function ItemPane({
  item,
  assessment,
  state,
  everyone,
  actions,
}: {
  item: FeedItem
  assessment: ReviewStateItem | null
  state: State
  everyone: boolean
  actions: InboxActions
}) {
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const act = async (fn: () => Promise<void>) => {
    setError(null)
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const review = item.column === "Review"
  const why = review
    ? item.kind === "pr"
      ? `This pull request waits for ${everyone ? "a" : "your"} review.`
      : `The work on this issue waits for ${everyone ? "a" : "your"} review.`
    : "Agents stopped on this issue until a person decides. Spec it in a session with the conductor, or start a run once it is decided."
  const facts: [string, React.ReactNode][] = [
    ["Factory", factoryName(state, item.factory)],
    ["Repository", <span className="font-mono">{item.repo}</span>],
  ]
  if (item.author) facts.push(["Author", item.author])
  if (item.assignees?.length) facts.push(["Assigned to", item.assignees.join(", ")])
  if (item.pulls?.length) facts.push(["Pull requests", item.pulls.map((n) => `#${n}`).join(", ")])
  if (item.draft) facts.push(["State", "Draft"])
  if (item.run)
    facts.push([
      "Last run",
      [item.run.stage, item.run.seat, item.run.reason && `stopped: ${item.run.reason}`].filter(Boolean).join(" · ") || "started",
    ])
  if (assessment) {
    if (assessment.head.sha) {
      facts.push([
        "Published head",
        <span className="font-mono text-xs">
          {assessment.head.sha.slice(0, 12)}
          {assessment.head.changed_during_read ? " (moved during read)" : ""}
        </span>,
      ])
    }
    facts.push([
      "Proof receipt",
      assessment.receipt.n !== null
        ? `${assessment.receipt.status} · check-${assessment.receipt.n} @ ${(assessment.receipt.sha ?? "").slice(0, 12)}`
        : assessment.receipt.status,
    ])
    if (assessment.suites.status !== "not_configured") {
      facts.push(["Required suites", assessment.suites.status])
    }
    facts.push(["CI checks", assessment.checks.status])
    if (assessment.board.configured) {
      facts.push([
        "Board",
        `${assessment.board.project} · ${assessment.board.status}${
          assessment.board.discrepancies.length ? ` (${assessment.board.discrepancies.length} mismatch)` : ""
        }`,
      ])
    }
  }
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <article className="mx-auto w-full max-w-2xl space-y-6 p-4 md:p-8">
        <header className="space-y-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-semibold tracking-tight text-balance">{item.title}</h2>
              {assessment && <ReviewStateBadge assessment={assessment} />}
            </div>
            <p className="flex items-center gap-1.5 text-sm text-muted-foreground [&_svg]:size-3.5">
              {item.kind === "pr" ? <GitPullRequestIcon /> : <CircleDotIcon />}
              <span className="font-mono text-xs">{ref(item)}</span>
              <span aria-hidden>·</span>
              <span>{item.column + (item.order ? ` · ${item.order}` : "")}</span>
            </p>
          </div>
          <p className="max-w-prose text-sm text-muted-foreground">{assessment?.summary || why}</p>
          {assessment && <ReviewStateWarnings assessment={assessment} />}
        </header>
        <div className="flex flex-wrap gap-2">
          {item.kind === "issue" && !review && (
            <>
              {actions.onSpec && (
                <Button size="sm" disabled={busy} onClick={() => act(() => actions.onSpec!(issueRef(item), item.factory))}>
                  <MessageSquareIcon /> Spec in session
                </Button>
              )}
              <Button size="sm" variant="outline" disabled={busy} onClick={() => act(() => actions.onStart(issueRef(item), item.factory))}>
                <PlayIcon /> Start run
              </Button>
            </>
          )}
          {item.kind === "issue" && review && (
            <Button size="sm" onClick={() => actions.onOpen(issueRef(item))}>
              <MaximizeIcon /> Open session
            </Button>
          )}
          {item.url && (
            <Button size="sm" variant={item.kind === "pr" ? "default" : "outline"} asChild>
              <a href={item.url} target="_blank" rel="noreferrer">
                <ExternalLinkIcon /> {item.kind === "pr" ? "Review on GitHub" : "Open on GitHub"}
              </a>
            </Button>
          )}
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <dl className="divide-y rounded-lg border text-sm">
          {facts.map(([k, v]) => (
            <div key={k} className="grid grid-cols-[8rem_1fr] gap-3 px-4 py-2.5">
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="min-w-0 break-words">{v}</dd>
            </div>
          ))}
        </dl>
      </article>
    </div>
  )
}
