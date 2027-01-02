// Activity: unified timeline across every factory with one row per factory and issue (collapsing runs and linked
// live/T3 sessions) plus unlinked chats, ordered newest movement first and grouped by day, with cached GitHub
// titles and PR states, Refresh, server-side search, factory and stage filters, and paging over GET /api/activity.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { PullRequestChip, SessionChip, StageBadge, WorktreeLinks } from "@/components/issue-links"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { Item, ItemActions, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { stopHeadline, type ActivityCounts, type ActivityItem, type ActivityPage, type State } from "@/lib/api"
import { STAGE_LABELS, STAGE_ORDER } from "@/lib/sessions"
import { cn } from "@/lib/utils"
import { ActivityIcon, LoaderIcon, SearchIcon } from "lucide-react"
import { PageHeader, ReadAt, RefreshButton, Warnings } from "./page"

type Status = Parameters<typeof StatusIcon>[0]["status"]

const PAGE_SIZE = 50
const MAX_PAGE_SIZE = 200
const EMPTY_COUNTS: ActivityCounts = {
  all: 0,
  spec: 0,
  building: 0,
  checking: 0,
  waiting: 0,
  review: 0,
  merged: 0,
  closed: 0,
  stopped: 0,
}

const DOING: Record<string, string> = {
  new: "Starting",
  running: "Running",
  waiting: "Waiting for your answer",
  idle: "Open: your turn",
  closed: "Closed: a new message opens it again",
  finished: "Finished",
  cancelled: "Cancelled",
  failed: "Failed",
  stale: "Stopped without recording a stop",
}

const when = (iso: string | null | undefined) => {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

function activityUrl(
  query: string,
  factory: string,
  stage: string,
  offset: number,
  limit: number,
  refresh = false,
): string {
  const params = new URLSearchParams()
  const q = query.trim()
  if (q) params.set("q", q)
  if (factory !== "all") params.set("factory", factory)
  if (stage !== "all") params.set("stage", stage)
  params.set("offset", String(offset))
  params.set("limit", String(limit))
  if (refresh) params.set("refresh", "1")
  return `/api/activity?${params.toString()}`
}

const rowKey = (x: ActivityItem) => `${x.factory}:${x.id}` // two factories may each have a row for one issue

function mergeUnique(prev: ActivityItem[], next: ActivityItem[]): ActivityItem[] {
  const seen = new Set(prev.map(rowKey))
  const out = [...prev]
  for (const item of next) {
    if (!seen.has(rowKey(item))) {
      seen.add(rowKey(item))
      out.push(item)
    }
  }
  return out
}

/** Reload up to `wantCount` items across `/api/activity` pages so filtered items never keep a stale tail. */
async function fetchWindow(
  query: string,
  factory: string,
  stage: string,
  wantCount: number,
  signal: AbortSignal,
  refresh = false,
): Promise<ActivityPage | null> {
  let collected: ActivityItem[] = []
  let offset = 0
  let lastPage: ActivityPage | null = null
  while (offset < wantCount) {
    const chunk = Math.min(MAX_PAGE_SIZE, wantCount - offset)
    const res = await fetch(activityUrl(query, factory, stage, offset, chunk, refresh && offset === 0), {
      cache: "no-store",
      signal,
    })
    if (!res.ok) return null
    const page = (await res.json()) as ActivityPage
    lastPage = page
    collected = offset === 0 ? page.items : mergeUnique(collected, page.items)
    if (!page.has_more || page.next_offset === null || page.items.length === 0) break
    offset = page.next_offset
  }
  if (!lastPage) return null
  return { ...lastPage, items: collected }
}

export const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

export function dayLabel(d: Date | null, today: number): string {
  if (!d) return "No time recorded"
  const day = startOfDay(d)
  if (day === today) return "Today"
  if (day === today - 86_400_000) return "Yesterday"
  return d.toLocaleDateString(undefined, {
    weekday: "long",
    month: "short",
    day: "numeric",
    ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }),
  })
}

/** Today's times are relative while fresh ("4 min ago"), then the clock time; older days show the clock time. */
function timeLabel(d: Date, now: number, today: number): string {
  const mins = Math.round((now - d.getTime()) / 60_000)
  if (startOfDay(d) === today && mins < 60) return mins < 1 ? "just now" : `${mins} min ago`
  return d.toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  })
}

function descriptionLine(item: ActivityItem): string {
  if (item.kind === "chat") {
    return item.status === "waiting" && item.question ? item.question : (DOING[item.status] ?? item.status)
  }
  const primary = item.primary_session
  const statusLine =
    primary.status === "waiting"
      ? primary.kind === "run"
        ? stopHeadline(primary.question ?? null)
        : primary.question || "Waiting for your answer"
      : primary.kind === "run" && primary.active && primary.step
        ? `Running ${primary.step}`
        : (DOING[primary.status] ?? primary.status)
  return [item.github_title ? item.id : null, statusLine].filter(Boolean).join(" · ")
}

export function Activity({ state, onOpen }: { state: State; onOpen: (id: string) => void }) {
  const [factory, setFactory] = React.useState("all")
  const [stage, setStage] = React.useState("all")
  const [query, setQuery] = React.useState("")
  const [items, setItems] = React.useState<ActivityItem[]>([])
  const [total, setTotal] = React.useState(0)
  const [filteredTotal, setFilteredTotal] = React.useState(0)
  const [counts, setCounts] = React.useState<ActivityCounts>(EMPTY_COUNTS)
  const [warnings, setWarnings] = React.useState<string[]>([])
  const [readAt, setReadAt] = React.useState<string | undefined>(undefined)
  const [hasMore, setHasMore] = React.useState(false)
  const [nextOffset, setNextOffset] = React.useState<number | null>(null)
  const [loaded, setLoaded] = React.useState(false)
  const [refreshing, setRefreshing] = React.useState(false)
  const [loadingMore, setLoadingMore] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [rowError, setRowError] = React.useState<{ id: string; message: string } | null>(null)
  const [reloadTick, setReloadTick] = React.useState(0)
  const forceRefreshRef = React.useRef(false)
  const itemsLenRef = React.useRef(0)
  itemsLenRef.current = items.length
  const reqSeqRef = React.useRef(0)
  const ids = React.useId()

  const applyPage = React.useCallback((page: ActivityPage) => {
    setItems(page.items)
    setTotal(page.total)
    setFilteredTotal(page.filtered_total)
    setCounts(page.counts)
    setWarnings(page.warnings ?? [])
    setReadAt(page.read_at)
    setHasMore(page.has_more)
    setNextOffset(page.next_offset)
    setLoaded(true)
  }, [])

  // Load page 1 whenever filters change or a manual refresh/retry runs.
  React.useEffect(() => {
    const seq = ++reqSeqRef.current
    const abort = new AbortController()
    const doRefresh = forceRefreshRef.current
    forceRefreshRef.current = false
    setError(null)
    if (doRefresh) setRefreshing(true)
    fetch(activityUrl(query, factory, stage, 0, PAGE_SIZE, doRefresh), { cache: "no-store", signal: abort.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`/api/activity: HTTP ${res.status}`)
        return (await res.json()) as ActivityPage
      })
      .then((page) => {
        if (abort.signal.aborted || seq !== reqSeqRef.current) return
        applyPage(page)
      })
      .catch((e) => {
        if (abort.signal.aborted || seq !== reqSeqRef.current) return
        setError((e as Error).message)
        setLoaded(true)
      })
      .finally(() => {
        if (!abort.signal.aborted && seq === reqSeqRef.current) setRefreshing(false)
      })
    return () => abort.abort()
  }, [query, factory, stage, reloadTick, applyPage])

  // Refresh the full visible window quietly only when /api/state actually changed (skipped on HTTP 304).
  const lastStateRef = React.useRef(state)
  React.useEffect(() => {
    if (lastStateRef.current === state) return
    lastStateRef.current = state
    const seq = ++reqSeqRef.current
    const abort = new AbortController()
    const wantCount = Math.max(PAGE_SIZE, itemsLenRef.current)
    fetchWindow(query, factory, stage, wantCount, abort.signal)
      .then((page) => {
        if (!page || abort.signal.aborted || seq !== reqSeqRef.current) return
        applyPage(page)
      })
      .catch(() => {})
    return () => abort.abort()
  }, [state, query, factory, stage, applyPage])

  const triggerRefresh = () => {
    forceRefreshRef.current = true
    setReloadTick((n) => n + 1)
  }

  const loadMore = async () => {
    if (!hasMore || nextOffset === null || loadingMore) return
    const seq = reqSeqRef.current
    setLoadingMore(true)
    setError(null)
    try {
      const res = await fetch(activityUrl(query, factory, stage, nextOffset, PAGE_SIZE), { cache: "no-store" })
      if (!res.ok) throw new Error(`/api/activity: HTTP ${res.status}`)
      const page = (await res.json()) as ActivityPage
      if (seq !== reqSeqRef.current) return
      setItems((prev) => mergeUnique(prev, page.items))
      setTotal(page.total)
      setFilteredTotal(page.filtered_total)
      setCounts(page.counts)
      setWarnings(page.warnings ?? [])
      setReadAt(page.read_at)
      setHasMore(page.has_more)
      setNextOffset(page.next_offset)
    } catch (e) {
      if (seq === reqSeqRef.current) setError((e as Error).message)
    } finally {
      setLoadingMore(false)
    }
  }

  const words = query.trim()
  const filtered = factory !== "all" || stage !== "all" || !!words
  const now = Date.now()
  const today = startOfDay(new Date(now))
  const days: { label: string; rows: { item: ActivityItem; at: Date | null }[] }[] = []
  for (const item of items) {
    const at = when(item.updated_at)
    const label = dayLabel(at, today)
    if (days[days.length - 1]?.label !== label) days.push({ label, rows: [] })
    days[days.length - 1].rows.push({ item, at })
  }
  const many = state.factories.length > 1
  const name = (id: string | null) => state.factories.find((f) => f.id === id)?.name ?? id ?? ""

  return (
    <>
      <PageHeader
        trail={["Activity"]}
        actions={
          <>
            <ReadAt at={readAt} />
            <RefreshButton loading={refreshing} onClick={triggerRefresh} />
          </>
        }
      />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-6 px-3 py-4 md:px-4 md:py-6">
          <div className="flex flex-wrap items-center gap-2">
            <InputGroup className="h-8 w-full sm:w-64">
              <InputGroupAddon>
                <SearchIcon />
              </InputGroupAddon>
              <InputGroupInput
                aria-label="Search issues and sessions"
                placeholder="Search issues and sessions"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </InputGroup>
            {many && (
              <Select value={factory} onValueChange={setFactory}>
                <SelectTrigger
                  aria-label="Factory"
                  data-testid="factory-filter"
                  size="sm"
                  className="flex-1 text-xs sm:w-36 sm:flex-none"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All factories</SelectItem>
                  {state.factories.map((f) => (
                    <SelectItem key={f.id} value={f.id}>
                      {f.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            <Select value={stage} onValueChange={setStage}>
              <SelectTrigger
                aria-label="Stage"
                data-testid="stage-filter"
                size="sm"
                className="flex-1 text-xs sm:w-44 sm:flex-none"
              >
                <SelectValue>{stage === "all" ? "All stages" : STAGE_LABELS[stage as keyof typeof STAGE_LABELS]}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All stages</SelectItem>
                {STAGE_ORDER.map((s) => (
                  <SelectItem key={s} value={s}>
                    {STAGE_LABELS[s]} <span className="text-muted-foreground tabular-nums">{counts[s]}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span
              className="w-full text-right text-xs text-muted-foreground tabular-nums sm:ml-auto sm:w-auto"
              data-testid="activity-count"
            >
              {filtered ? `${filteredTotal} of ${total}` : total} {total === 1 ? "item" : "items"}
            </span>
          </div>

          {error && (
            <div className="space-y-2">
              <Warnings title="Could not load activity" items={[error]} />
              <Button variant="outline" size="sm" onClick={() => setReloadTick((n) => n + 1)}>
                Retry
              </Button>
            </div>
          )}

          {warnings.length > 0 && <Warnings title="Some GitHub details could not be loaded" items={warnings} />}

          {!loaded && (
            <div className="space-y-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="flex items-center gap-3 py-2">
                  <Skeleton className="size-4 rounded-full" />
                  <div className="flex-1 space-y-1.5">
                    <Skeleton className="h-3.5 w-1/3" />
                    <Skeleton className="h-3 w-1/2" />
                  </div>
                </div>
              ))}
            </div>
          )}

          {days.map((d, i) => (
            <section key={d.label} aria-labelledby={`${ids}-day-${i}`} className="space-y-1">
              <h2 id={`${ids}-day-${i}`} className="text-xs font-medium text-muted-foreground">
                {d.label}
              </h2>
              <ul data-testid="activity" className="-mx-3">
                {d.rows.map(({ item, at }) => {
                  const isIssue = item.kind === "issue"
                  const primaryTarget = isIssue ? item.primary_session.id : item.id
                  const otherSessions = isIssue ? item.sessions.slice(1) : []
                  const pr = isIssue ? item.pull_request : null
                  const worktree = isIssue ? item.worktree : null
                  const hasLinks = otherSessions.length > 0 || !!pr || !!worktree
                  return (
                    <li key={rowKey(item)} data-testid="activity-item" data-issue={isIssue ? item.id : undefined}>
                      <Item size="sm" className="items-start py-2.5 hover:bg-muted/50">
                        <ItemMedia variant="icon" className={cn("mt-0.5", item.status !== "waiting" && "text-muted-foreground")}>
                          <StatusIcon status={item.status as Status} />
                        </ItemMedia>
                        <ItemContent className="min-w-0 flex-1 gap-1">
                          <button
                            type="button"
                            data-testid="activity-primary"
                            onClick={() => onOpen(primaryTarget)}
                            className="w-full min-w-0 rounded-sm text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          >
                            <ItemTitle className="w-full flex-wrap items-center gap-x-2 gap-y-0.5">
                              <span className="min-w-0 truncate">{item.title}</span>
                              <StageBadge stage={item.stage} label={item.stage_label} />
                            </ItemTitle>
                            <ItemDescription className="mt-0.5 text-xs">
                              <span className="flex min-w-0 flex-wrap items-center gap-x-1">
                                <span className="truncate">{descriptionLine(item)}</span>
                                {many && item.factory && <span className="shrink-0">· {name(item.factory)}</span>}
                              </span>
                            </ItemDescription>
                          </button>
                          {hasLinks && isIssue && (
                            <div className="flex flex-wrap items-center gap-1.5 pt-0.5" data-testid="row-links">
                              {otherSessions.map((s) => (
                                <SessionChip key={s.id} session={s} onOpen={onOpen} />
                              ))}
                              {pr && <PullRequestChip pr={pr} />}
                              {worktree && (
                                <WorktreeLinks
                                  issueId={item.id}
                                  factory={item.factory}
                                  worktree={worktree}
                                  backend={state.chat_backend}
                                  onError={(message) => setRowError({ id: rowKey(item), message })}
                                />
                              )}
                            </div>
                          )}
                          {rowError?.id === rowKey(item) && (
                            <p role="alert" className="text-xs text-destructive">
                              {rowError.message}
                            </p>
                          )}
                        </ItemContent>
                        <ItemActions className="self-start pt-0.5 text-xs text-muted-foreground tabular-nums">
                          {at && (
                            <time dateTime={at.toISOString()} title={at.toLocaleString()}>
                              {timeLabel(at, now, today)}
                            </time>
                          )}
                        </ItemActions>
                      </Item>
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}

          {hasMore && (
            <div className="flex flex-col items-center gap-2 pt-2 pb-4">
              <Button
                variant="outline"
                size="sm"
                data-testid="activity-load-more"
                disabled={loadingMore}
                onClick={() => void loadMore()}
              >
                {loadingMore && <LoaderIcon className="animate-spin" />}
                {loadingMore ? "Loading…" : "Load more"}
              </Button>
              <span className="text-xs text-muted-foreground tabular-nums">
                Showing {items.length} of {filteredTotal}
              </span>
            </div>
          )}

          {loaded && !error && !items.length && (
            <Empty className="border py-12" data-testid="empty">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <ActivityIcon />
                </EmptyMedia>
                <EmptyTitle>{filtered ? "No items match" : "No activity yet"}</EmptyTitle>
                <EmptyDescription>
                  {filtered
                    ? "Try other words, or another factory or stage."
                    : "Sessions you start from Home, and the ones conductor starts on issues, show up here as they move."}
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                {filtered ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setFactory("all")
                      setStage("all")
                      setQuery("")
                    }}
                  >
                    Clear filters
                  </Button>
                ) : (
                  <Button size="sm" onClick={() => onOpen("new")}>
                    Start a session
                  </Button>
                )}
              </EmptyContent>
            </Empty>
          )}
        </div>
      </div>
    </>
  )
}
