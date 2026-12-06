// Activity: every session across the factories as a timeline, newest movement first, grouped by day, with search,
// factory and status filters.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { Item, ItemActions, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { stopHeadline, type State } from "@/lib/api"
import { cn } from "@/lib/utils"
import { ActivityIcon, SearchIcon } from "lucide-react"
import { PageHeader } from "./page"

type Status = Parameters<typeof StatusIcon>[0]["status"]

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
  { id: "waiting", label: "Waiting for you", has: ["waiting"] },
  { id: "running", label: "Running", has: ["running", "new"] },
  { id: "open", label: "Open", has: ["idle"] },
  { id: "done", label: "Finished", has: ["finished", "closed"] },
  { id: "stopped", label: "Stopped", has: ["cancelled", "failed", "stale"] },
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

function entries(state: State): Entry[] {
  return [
    ...state.threads.map((t) => ({
      id: t.id,
      title: t.id,
      factory: t.factory,
      status: t.status,
      line: t.status === "waiting" ? stopHeadline(t.question) : (DOING[t.status] ?? t.status),
      at: when(t.updated_at),
    })),
    ...state.chats.map((c) => ({
      id: c.id,
      title: c.title,
      factory: c.factory as string | null,
      status: c.status as Status,
      line: [c.status === "waiting" && c.question ? c.question : (DOING[c.status] ?? c.status), c.issue].filter(Boolean).join(" · "),
      at: when(c.updated_at),
    })),
  ].sort((a, b) => (b.at?.getTime() ?? 0) - (a.at?.getTime() ?? 0))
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
  const ids = React.useId()
  const all = React.useMemo(() => entries(state), [state])
  const words = query.trim().toLowerCase()
  const has = BUCKETS.find((b) => b.id === bucket)?.has as readonly string[] | undefined
  // `near` passes the factory filter and the search; the status menu counts it, so its numbers match what a pick shows.
  const near = all.filter(
    (e) =>
      (factory === "all" || e.factory === factory) &&
      (!words || `${e.title} ${e.line} ${e.id}`.toLowerCase().includes(words)),
  )
  const shown = has ? near.filter((e) => has.includes(e.status)) : near
  const filtered = factory !== "all" || bucket !== "all" || !!words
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
  const count = (b: (typeof BUCKETS)[number]) => near.filter((e) => (b.has as readonly string[]).includes(e.status)).length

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
                    {b.label} <span className="text-muted-foreground tabular-nums">{count(b)}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span
              className="w-full text-right text-xs text-muted-foreground tabular-nums sm:ml-auto sm:w-auto"
              data-testid="activity-count"
            >
              {filtered ? `${shown.length} of ${all.length}` : all.length} {all.length === 1 ? "session" : "sessions"}
            </span>
          </div>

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

          {!shown.length && (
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
