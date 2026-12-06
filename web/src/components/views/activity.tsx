// Activity: every session across the factories as a timeline, newest movement first, grouped by day, with server-side
// search, factory and status filters, and paging over GET /api/activity.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { Item, ItemActions, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { stopHeadline, type ActivityCounts, type ActivityItem, type ActivityPage, type State } from "@/lib/api"
import { cn } from "@/lib/utils"
import { ActivityIcon, LoaderIcon, SearchIcon } from "lucide-react"
import { PageHeader, Warnings } from "./page"

type Status = Parameters<typeof StatusIcon>[0]["status"]

const PAGE_SIZE = 50
const MAX_PAGE_SIZE = 200
const EMPTY_COUNTS: ActivityCounts = { all: 0, waiting: 0, running: 0, open: 0, done: 0, stopped: 0 }

/** One session as the timeline shows it: a run on an issue or a session with a conductor, alike. */
type Entry = {
  id: string
  title: string
  factory: string | null
  status: Status
  line: string
  at: Date | null
}

/** The status filter's buckets, in the order a person cares about them. */
const BUCKETS = [
  { id: "waiting", label: "Waiting for you" },
  { id: "running", label: "Running" },
  { id: "open", label: "Open" },
  { id: "done", label: "Finished" },
  { id: "stopped", label: "Stopped" },
] as const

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

function toEntry(item: ActivityItem): Entry {
  if (item.kind === "thread") {
    return {
      id: item.id,
      title: item.title || item.id,
      factory: item.factory,
      status: item.status,
      line: item.status === "waiting" ? stopHeadline(item.question) : (DOING[item.status] ?? item.status),
      at: when(item.updated_at),
    }
  }
  return {
    id: item.id,
    title: item.title,
    factory: item.factory as string | null,
    status: item.status as Status,
    line: [item.status === "waiting" && item.question ? item.question : (DOING[item.status] ?? item.status), item.issue]
      .filter(Boolean)
      .join(" · "),
    at: when(item.updated_at),
  }
}

function activityUrl(query: string, factory: string, bucket: string, offset: number, limit: number): string {
  const params = new URLSearchParams()
  const q = query.trim()
  if (q) params.set("q", q)
  if (factory !== "all") params.set("factory", factory)
  if (bucket !== "all") params.set("status", bucket)
  params.set("offset", String(offset))
  params.set("limit", String(limit))
  return `/api/activity?${params.toString()}`
}

function mergeUnique(prev: ActivityItem[], next: ActivityItem[]): ActivityItem[] {
  const seen = new Set(prev.map((x) => x.id))
  const out = [...prev]
  for (const item of next) {
    if (!seen.has(item.id)) {
      seen.add(item.id)
      out.push(item)
    }
  }
  return out
}

/** Reload up to `wantCount` items across `/api/activity` pages so filtered items never keep a stale tail. */
async function fetchWindow(
  query: string,
  factory: string,
  bucket: string,
  wantCount: number,
  signal: AbortSignal,
): Promise<ActivityPage | null> {
  let collected: ActivityItem[] = []
  let offset = 0
  let lastPage: ActivityPage | null = null
  while (offset < wantCount) {
    const chunk = Math.min(MAX_PAGE_SIZE, wantCount - offset)
    const res = await fetch(activityUrl(query, factory, bucket, offset, chunk), { cache: "no-store", signal })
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

export function Activity({ state, onOpen }: { state: State; onOpen: (id: string) => void }) {
  const [factory, setFactory] = React.useState("all")
  const [bucket, setBucket] = React.useState("all")
  const [query, setQuery] = React.useState("")
  const [items, setItems] = React.useState<ActivityItem[]>([])
  const [total, setTotal] = React.useState(0)
  const [filteredTotal, setFilteredTotal] = React.useState(0)
  const [counts, setCounts] = React.useState<ActivityCounts>(EMPTY_COUNTS)
  const [hasMore, setHasMore] = React.useState(false)
  const [nextOffset, setNextOffset] = React.useState<number | null>(null)
  const [loaded, setLoaded] = React.useState(false)
  const [loadingMore, setLoadingMore] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [reloadTick, setReloadTick] = React.useState(0)
  const itemsLenRef = React.useRef(0)
  itemsLenRef.current = items.length
  const reqSeqRef = React.useRef(0)
  const ids = React.useId()

  // Load page 1 whenever filters change or a manual retry runs.
  React.useEffect(() => {
    const seq = ++reqSeqRef.current
    const abort = new AbortController()
    setError(null)
    fetch(activityUrl(query, factory, bucket, 0, PAGE_SIZE), { cache: "no-store", signal: abort.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`/api/activity: HTTP ${res.status}`)
        return (await res.json()) as ActivityPage
      })
      .then((page) => {
        if (abort.signal.aborted || seq !== reqSeqRef.current) return
        setItems(page.items)
        setTotal(page.total)
        setFilteredTotal(page.filtered_total)
        setCounts(page.counts)
        setHasMore(page.has_more)
        setNextOffset(page.next_offset)
        setLoaded(true)
      })
      .catch((e) => {
        if (abort.signal.aborted || seq !== reqSeqRef.current) return
        setError((e as Error).message)
        setLoaded(true)
      })
    return () => abort.abort()
  }, [query, factory, bucket, reloadTick])

  // Refresh the full visible window quietly only when /api/state actually changed (skipped on HTTP 304).
  const lastStateRef = React.useRef(state)
  React.useEffect(() => {
    if (lastStateRef.current === state) return
    lastStateRef.current = state
    const seq = ++reqSeqRef.current
    const abort = new AbortController()
    const wantCount = Math.max(PAGE_SIZE, itemsLenRef.current)
    fetchWindow(query, factory, bucket, wantCount, abort.signal)
      .then((page) => {
        if (!page || abort.signal.aborted || seq !== reqSeqRef.current) return
        setItems(page.items)
        setHasMore(page.has_more)
        setNextOffset(page.next_offset)
        setTotal(page.total)
        setFilteredTotal(page.filtered_total)
        setCounts(page.counts)
        setLoaded(true)
      })
      .catch(() => {})
    return () => abort.abort()
  }, [state, query, factory, bucket])

  const loadMore = async () => {
    if (!hasMore || nextOffset === null || loadingMore) return
    const seq = reqSeqRef.current
    setLoadingMore(true)
    setError(null)
    try {
      const res = await fetch(activityUrl(query, factory, bucket, nextOffset, PAGE_SIZE), { cache: "no-store" })
      if (!res.ok) throw new Error(`/api/activity: HTTP ${res.status}`)
      const page = (await res.json()) as ActivityPage
      if (seq !== reqSeqRef.current) return
      setItems((prev) => mergeUnique(prev, page.items))
      setTotal(page.total)
      setFilteredTotal(page.filtered_total)
      setCounts(page.counts)
      setHasMore(page.has_more)
      setNextOffset(page.next_offset)
    } catch (e) {
      if (seq === reqSeqRef.current) setError((e as Error).message)
    } finally {
      setLoadingMore(false)
    }
  }

  const words = query.trim()
  const filtered = factory !== "all" || bucket !== "all" || !!words
  const shown = React.useMemo(() => items.map(toEntry), [items])
  const now = Date.now()
  const today = startOfDay(new Date(now))
  const days: { label: string; rows: Entry[] }[] = []
  for (const e of shown) {
    const label = dayLabel(e.at, today)
    if (days[days.length - 1]?.label !== label) days.push({ label, rows: [] })
    days[days.length - 1].rows.push(e)
  }
  const many = state.factories.length > 1
  const name = (id: string | null) => state.factories.find((f) => f.id === id)?.name ?? id ?? ""

  return (
    <>
      <PageHeader trail={["Activity"]} />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-6 px-3 py-4 md:px-4 md:py-6">
          <div className="flex flex-wrap items-center gap-2">
            <InputGroup className="h-8 w-full sm:w-64">
              <InputGroupAddon>
                <SearchIcon />
              </InputGroupAddon>
              <InputGroupInput
                aria-label="Search sessions"
                placeholder="Search sessions"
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
            <Select value={bucket} onValueChange={setBucket}>
              <SelectTrigger
                aria-label="Status"
                data-testid="status-filter"
                size="sm"
                className="flex-1 text-xs sm:w-40 sm:flex-none"
              >
                <SelectValue>{BUCKETS.find((b) => b.id === bucket)?.label ?? "All statuses"}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All statuses</SelectItem>
                {BUCKETS.map((b) => (
                  <SelectItem key={b.id} value={b.id}>
                    {b.label} <span className="text-muted-foreground tabular-nums">{counts[b.id]}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span
              className="w-full text-right text-xs text-muted-foreground tabular-nums sm:ml-auto sm:w-auto"
              data-testid="activity-count"
            >
              {filtered ? `${filteredTotal} of ${total}` : total} {total === 1 ? "session" : "sessions"}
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
                {d.rows.map((e) => (
                  <li key={e.id}>
                    <Item asChild size="sm" className="py-2 hover:bg-muted/50">
                      <button type="button" onClick={() => onOpen(e.id)} className="text-left">
                        <ItemMedia variant="icon" className={cn(e.status !== "waiting" && "text-muted-foreground")}>
                          <StatusIcon status={e.status} />
                        </ItemMedia>
                        <ItemContent className="min-w-0 gap-0.5">
                          <ItemTitle className="w-full truncate">{e.title}</ItemTitle>
                          <ItemDescription className="text-xs">
                            <span className="flex min-w-0 gap-1">
                              <span className="truncate">{e.line}</span>
                              {many && <span className="shrink-0">· {name(e.factory)}</span>}
                            </span>
                          </ItemDescription>
                        </ItemContent>
                        <ItemActions className="self-start pt-0.5 text-xs text-muted-foreground tabular-nums">
                          {e.at && (
                            <time dateTime={e.at.toISOString()} title={e.at.toLocaleString()}>
                              {timeLabel(e.at, now, today)}
                            </time>
                          )}
                        </ItemActions>
                      </button>
                    </Item>
                  </li>
                ))}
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

          {loaded && !error && !shown.length && (
            <Empty className="border py-12" data-testid="empty">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <ActivityIcon />
                </EmptyMedia>
                <EmptyTitle>{filtered ? "No sessions match" : "No sessions yet"}</EmptyTitle>
                <EmptyDescription>
                  {filtered
                    ? "Try other words, or another factory or status."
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
                      setBucket("all")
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
