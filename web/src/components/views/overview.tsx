// One factory's Overview: its front page. What the factory is for, what in it waits on you, its live sessions, then
// one line each for its Queue, its health and its Setup, each leading into that view. Reads the overview, queue and
// setup endpoints the other views already use, and the live sessions from /api/state; writes nothing.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Item, ItemActions, ItemContent, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Skeleton } from "@/components/ui/skeleton"
import { STATUS_WORD, stopHeadline, waitingChats, waitingThreads, type Factory, type FeedItem, type Inbox as InboxData, type State, type ViewData } from "@/lib/api"
import { cn } from "@/lib/utils"
import { ArrowRightIcon, CircleCheckIcon, CircleDotIcon, CircleXIcon, ExternalLinkIcon, GitPullRequestIcon } from "lucide-react"
import { Meta } from "./home"
import { useJSON, Warnings, type JSONState } from "./page"

export type Overview = {
  purpose: string | null
  repos: string[]
  runs: { running: number; waiting: number }
  benchmarks: "none" | "pass" | "fail"
  benchmark_errors: string[]
  median_sessions: string | null
  corrections_per_change: number | null
  scores: string
}
type Queue = { columns: string[]; items: FeedItem[]; errors: string[] }
type Seat = { harness?: string; model?: string; vendor?: string; effort?: string }
type Setup = { agents: { source: string | null; seats?: Record<string, Seat[]>; missing?: string; error?: string } }

const STEP: Record<string, string> = { spec: "Spec", build: "Builder", check: "Checker", done: "Done" }

type Open = (id: string) => void

export function OverviewView({
  factory,
  state,
  inbox,
  onOpen,
}: {
  factory: Factory
  state: State
  inbox: JSONState<InboxData>
  onOpen: Open
}) {
  const overview = useJSON<ViewData<Overview>>(`/api/factories/${factory.id}/overview`)
  const queue = useJSON<ViewData<Queue>>(`/api/factories/${factory.id}/queue`, { reloadOnFocus: true })
  const setup = useJSON<ViewData<Setup>>(`/api/factories/${factory.id}/setup`)
  const view = (name: string) => () => onOpen(`f:${factory.id}:${name}`)
  return (
    <div className="space-y-8 pb-10">
      <header className="space-y-1.5">
        <h1 className="text-xl font-semibold tracking-tight">{factory.name}</h1>
        {overview.data ? (
          <Purpose text={overview.data.purpose} />
        ) : overview.error ? (
          <Warnings title="Could not read this factory" items={[overview.error]} />
        ) : (
          <Skeleton className="h-4 w-2/3" />
        )}
      </header>
      <NeedsYou factory={factory} state={state} inbox={inbox} onOpen={onOpen} />
      <Sessions factory={factory} state={state} onOpen={onOpen} />
      <div className="divide-y rounded-lg border" data-testid="factory-facts">
        <QueueLine queue={queue} onOpen={view("queue")} />
        <HealthLine overview={overview} onOpen={view("quality")} />
        <SetupLine factory={factory} setup={setup} onOpen={view("setup")} />
      </div>
    </div>
  )
}

/** PRODUCT.md's first paragraph with its inline Markdown read: `code` as code, *emphasis* as emphasis, a web link as a
 * link, and a link into the repo, which has no page here, as its text. Three lines until opened, as it can run long. */
function Purpose({ text }: { text: string | null }) {
  const id = React.useId()
  const ref = React.useRef<HTMLParagraphElement>(null)
  const [open, setOpen] = React.useState(false)
  const [long, setLong] = React.useState(false)
  React.useLayoutEffect(() => {
    const p = ref.current
    if (!p || open) return
    let live = true
    const measure = () => live && setLong(p.scrollHeight > p.clientHeight + 1)
    measure()
    document.fonts?.ready.then(measure) // Geist arriving late can change the line count without resizing the box
    const ro = new ResizeObserver(measure)
    ro.observe(p)
    return () => {
      live = false
      ro.disconnect()
    }
  }, [text, open])
  if (!text) {
    return (
      <p className="max-w-prose text-sm text-muted-foreground" data-testid="purpose">
        This factory's PRODUCT.md has no purpose paragraph yet.
      </p>
    )
  }
  return (
    <div className="max-w-prose">
      <p
        ref={ref}
        id={id}
        data-testid="purpose"
        // A link cut off by the clamp can still take focus: focus opens the paragraph so it shows.
        onFocus={() => setOpen(true)}
        className={cn("text-sm/6 text-pretty text-muted-foreground", !open && "line-clamp-3")}
      >
        {inline(text)}
      </p>
      {(long || open) && (
        <Button
          variant="link"
          size="sm"
          className="h-auto border-0 p-0 py-0.5 text-foreground"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
        >
          {open ? "Show less" : "Show more"}
        </Button>
      )}
    </div>
  )
}

const INLINE = /(`[^`]+`|\[[^\]]+\]\([^)\s]+\)|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/

/** Inline Markdown as React nodes, never as HTML: code spans, links, strong and emphasis, nothing else. */
function inline(text: string): React.ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    if (i % 2 === 0) return part.replace(/\\([\\`*_[\]()#])/g, "$1")
    if (part.startsWith("`")) {
      return (
        <code key={i} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em] text-foreground">
          {part.slice(1, -1)}
        </code>
      )
    }
    if (part.startsWith("**")) {
      return (
        <strong key={i} className="font-medium text-foreground">
          {inline(part.slice(2, -2))}
        </strong>
      )
    }
    if (part.startsWith("*")) return <em key={i}>{inline(part.slice(1, -1))}</em>
    const [, label, href] = part.match(/^\[([^\]]+)\]\(([^)]+)\)$/)!
    return /^https?:\/\//.test(href) ? (
      <a
        key={i}
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="text-foreground underline underline-offset-2 hover:decoration-2"
      >
        {inline(label)}
      </a>
    ) : (
      <React.Fragment key={i}>{inline(label)}</React.Fragment>
    )
  })
}

function Head({ id, title, count, children }: { id: string; title: string; count?: number; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2">
      <h2 id={id} className="text-sm font-semibold">
        {title}
      </h2>
      {!!count && (
        <Badge variant="secondary" className="tabular-nums">
          {count}
        </Badge>
      )}
      <div className="ml-auto">{children}</div>
    </div>
  )
}

const Go = ({ label, onClick }: { label: string; onClick: () => void }) => (
  <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={onClick}>
    {label} <ArrowRightIcon />
  </Button>
)

const ref = (i: FeedItem) => (i.kind === "pr" ? `${i.repo} PR #${i.number}` : `${i.repo}#${i.number}`)
const mine = (factory: Factory, f: string | null | undefined) => f === factory.id

/** What waits on you in this factory, by the Inbox's own rule: its sessions waiting for your answer from live state,
 * then the items assigned to you or waiting on your review from the shared Mine Inbox. */
function NeedsYou({
  factory,
  state,
  inbox,
  onOpen,
}: {
  factory: Factory
  state: State
  inbox: JSONState<InboxData>
  onOpen: Open
}) {
  const runs = waitingThreads(state).filter((t) => mine(factory, t.factory))
  const chats = waitingChats(state).filter((c) => mine(factory, c.factory))
  const items = inbox.data?.items.filter((i) => mine(factory, i.factory)) ?? []
  const count = runs.length + chats.length + items.length
  // The Inbox reads every factory: drop the GitHub errors that name only another factory's repos, and keep the rest,
  // such as a failed GitHub login, which touches this factory too.
  const others = state.factories.filter((f) => f.id !== factory.id).flatMap((f) => f.repos)
  const errors =
    inbox.data?.errors.filter((e) => factory.repos.some((r) => e.includes(r)) || !others.some((r) => e.includes(r))) ?? []
  return (
    <section aria-labelledby="needs-title" className="space-y-3">
      <Head id="needs-title" title="Needs you" count={count}>
        <Go label="Inbox" onClick={() => onOpen("inbox")} />
      </Head>
      {inbox.error && !count ? (
        <Warnings title="Could not read what waits on you" items={[inbox.error]} />
      ) : !inbox.data && !count ? (
        <Skeleton className="h-14 w-full" />
      ) : !count ? (
        <p className="flex items-center gap-2 rounded-lg border px-4 py-3 text-sm text-muted-foreground" data-testid="nothing">
          <CircleCheckIcon className="size-4" />
          Nothing in {factory.name} waits on you.
        </p>
      ) : (
        <ul aria-label="Needs you" data-testid="needs-you" className="divide-y overflow-hidden rounded-lg border">
          {runs.map((t) => (
            <li key={t.id}>
              <Item className="rounded-none" data-testid="waiting-session">
                <ItemMedia variant="icon" className="text-amber-600 dark:text-amber-500">
                  <StatusIcon status={t.status} />
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="line-clamp-1">{stopHeadline(t.question)}</ItemTitle>
                  <Meta parts={[<span className="font-mono">{t.id}</span>, "waiting for your answer"]} />
                </ItemContent>
                <ItemActions>
                  <Button size="sm" onClick={() => onOpen(t.id)}>
                    Answer
                  </Button>
                </ItemActions>
              </Item>
            </li>
          ))}
          {chats.map((c) => (
            <li key={c.id}>
              <Item className="rounded-none" data-testid="waiting-session">
                <ItemMedia variant="icon" className="text-amber-600 dark:text-amber-500">
                  <StatusIcon status={c.status} />
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="line-clamp-1">{c.question || c.title}</ItemTitle>
                  <Meta parts={[c.question ? c.title : c.issue, c.backend === "t3" ? "waiting in T3 Code" : "waiting for your answer"]} />
                </ItemContent>
                <ItemActions>
                  <Button size="sm" onClick={() => onOpen(c.id)}>
                    Answer
                  </Button>
                </ItemActions>
              </Item>
            </li>
          ))}
          {items.map((i) => (
            <li key={`${i.kind}${ref(i)}`}>
              <Item className="rounded-none" data-testid="item">
                <ItemMedia variant="icon" className="text-muted-foreground">
                  {i.kind === "pr" ? <GitPullRequestIcon /> : <CircleDotIcon />}
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="line-clamp-1">{i.title}</ItemTitle>
                  <Meta parts={[<span className="font-mono">{ref(i)}</span>, i.column]} />
                </ItemContent>
                <ItemActions>
                  {i.kind === "issue" && (
                    <Button variant="outline" size="sm" onClick={() => onOpen(`${i.repo}#${i.number}`)}>
                      Open
                    </Button>
                  )}
                  {i.url && (
                    <Button variant="ghost" size="icon-sm" asChild>
                      <a href={i.url} target="_blank" rel="noreferrer" aria-label={`Open ${ref(i)} on GitHub`}>
                        <ExternalLinkIcon />
                      </a>
                    </Button>
                  )}
                </ItemActions>
              </Item>
            </li>
          ))}
        </ul>
      )}
      <Warnings title="Some of GitHub could not be read" items={errors} />
    </section>
  )
}

/** This factory's live sessions that are not waiting on you, as the sidebar counts them: running, or open for your
 * next message. */
function Sessions({ factory, state, onOpen }: { factory: Factory; state: State; onOpen: Open }) {
  const live = [
    ...state.threads
      .filter((t) => mine(factory, t.factory) && t.status !== "waiting" && (t.active || t.status === "running"))
      .map((t) => ({ id: t.id, title: t.id, status: t.status as string, at: t.updated_at ?? "" })),
    ...state.chats
      .filter((c) => mine(factory, c.factory) && !["waiting", "failed", "cancelled", "closed"].includes(c.status))
      .map((c) => ({ id: c.id, title: c.title, status: c.status as string, at: c.updated_at ?? "" })),
  ].sort((a, b) => b.at.localeCompare(a.at))
  return (
    <section aria-labelledby="sessions-title" className="space-y-3">
      <Head id="sessions-title" title="Sessions" count={live.length}>
        <Go label="Activity" onClick={() => onOpen("activity")} />
      </Head>
      {!live.length ? (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border px-4 py-3 text-sm text-muted-foreground">
          No open session in {factory.name}.
          <Button variant="outline" size="sm" className="ml-auto" onClick={() => onOpen("new")}>
            Start a session
          </Button>
        </p>
      ) : (
        <ul data-testid="sessions" className="-mx-3">
          {live.map((s) => (
            <li key={s.id}>
              <Item asChild size="sm" className="py-2 hover:bg-muted/50">
                <button type="button" onClick={() => onOpen(s.id)} className="text-left">
                  <ItemMedia variant="icon" className="text-muted-foreground">
                    <StatusIcon status={s.status as Parameters<typeof StatusIcon>[0]["status"]} />
                  </ItemMedia>
                  <ItemContent className="min-w-0">
                    <ItemTitle className="w-full truncate font-normal">{s.title}</ItemTitle>
                  </ItemContent>
                  <ItemActions className="text-xs text-muted-foreground">{STATUS_WORD[s.status] ?? s.status}</ItemActions>
                </button>
              </Item>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** One line of the facts box: a label, what it says, and the way into its view. */
function Line({
  label,
  go,
  onOpen,
  testid,
  children,
}: {
  label: string
  go: string
  onOpen: () => void
  testid: string
  children: React.ReactNode
}) {
  return (
    <section
      aria-label={label}
      data-testid={testid}
      className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr_auto] sm:items-center"
    >
      <h2 className="text-sm font-semibold">{label}</h2>
      <div className="min-w-0 text-sm">{children}</div>
      <Button variant="ghost" size="sm" className="-ml-2.5 justify-self-start text-muted-foreground sm:ml-0" onClick={onOpen}>
        {go} <ArrowRightIcon />
      </Button>
    </section>
  )
}

/** One fact in a row of facts. Facts are kept apart by space, not by dots, so a wrap never strands a separator. */
const Fact = ({ className, children }: { className?: string; children: React.ReactNode }) => (
  <span className={cn("whitespace-nowrap", className)}>{children}</span>
)
const Facts = ({ children }: { children: React.ReactNode }) => (
  <span className="flex flex-wrap items-center gap-x-4 gap-y-1">{children}</span>
)
const Loading = () => <Skeleton className="h-4 w-3/4" />

/** How many items sit in each Queue column, in the Queue's own order. */
function QueueLine({ queue, onOpen }: { queue: { data: Queue | null; error: string | null }; onOpen: () => void }) {
  const q = queue.data
  return (
    <Line label="Queue" go="Open Queue" onOpen={onOpen} testid="queue-line">
      {queue.error ? (
        <span className="text-destructive">Could not read the Queue: {queue.error}</span>
      ) : !q ? (
        <Loading />
      ) : !q.items.length ? (
        <span className="text-muted-foreground">Empty: no issue or pull request is on the board.</span>
      ) : (
        <Facts>
          {q.columns.map((c) => {
            const n = q.items.filter((x) => x.column === c).length
            return (
              <Fact key={c} className={cn(!n && "text-muted-foreground")}>
                {c} <span className="font-medium tabular-nums">{n}</span>
              </Fact>
            )
          })}
          {!!q.errors.length && (
            <span className="text-xs text-destructive">
              ({q.errors.length} {q.errors.length === 1 ? "repo" : "repos"} could not be read)
            </span>
          )}
        </Facts>
      )}
    </Line>
  )
}

/** All-time corrections per change and median sessions from the scores index, then the check-seat gate. Quality
 * has the last 30 days and the reasons. */
function HealthLine({ overview, onOpen }: { overview: { data: Overview | null; error: string | null }; onOpen: () => void }) {
  const o = overview.data
  const indexed = o?.scores.match(/^indexed (\d{4})-(\d{2})-(\d{2})/)
  const date = indexed
    ? new Date(Number(indexed[1]), Number(indexed[2]) - 1, Number(indexed[3])).toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
      })
    : null
  return (
    <Line label="Health" go="Open Quality" onOpen={onOpen} testid="health-line">
      {!o ? (
        overview.error ? <span className="text-muted-foreground">Unknown</span> : <Loading />
      ) : (
        <span className="flex flex-col gap-1">
          {date ? (
            <Facts>
              <Fact>
                <span className="font-medium tabular-nums">{o.corrections_per_change ?? "–"}</span> corrections per change
              </Fact>
              <Fact>
                median <span className="font-medium tabular-nums">{o.median_sessions ?? "–"}</span> sessions per run
              </Fact>
            </Facts>
          ) : o.scores.startsWith("No .hq/scores.db") ? (
            <span className="text-muted-foreground">No scores index yet</span>
          ) : (
            <span className="text-destructive" title={o.scores}>
              Could not read the scores index
            </span>
          )}
          <Facts>
            <Gate state={o.benchmarks} errors={o.benchmark_errors} />
            {date && <Fact className="text-xs text-muted-foreground">All-time figures, indexed {date}</Fact>}
          </Facts>
        </span>
      )}
    </Line>
  )
}

/** The check-seat benchmark gate; when it fails, how many seats it fails on. Quality has the reasons. */
function Gate({ state, errors }: { state: Overview["benchmarks"]; errors: string[] }) {
  if (state === "none") return <span className="text-muted-foreground">No check-seat gate</span>
  const pass = state === "pass"
  return (
    <span
      data-testid="gate"
      className={cn(
        "inline-flex items-center gap-1 font-medium",
        pass ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400",
      )}
    >
      {pass ? <CircleCheckIcon className="size-3.5" /> : <CircleXIcon className="size-3.5" />}
      Check-seat gate {pass ? "passing" : `failing · ${errors.length} ${errors.length === 1 ? "problem" : "problems"}`}
    </span>
  )
}

/** Who sits in each seat the factory sets, in jflow's step order, and the repos it connects. */
function SetupLine({
  factory,
  setup,
  onOpen,
}: {
  factory: Factory
  setup: { data: Setup | null; error: string | null }
  onOpen: () => void
}) {
  const a = setup.data?.agents
  const seats = Object.keys(STEP)
    .filter((step) => a?.seats?.[step]?.length)
    .map((step) => [step, a!.seats![step]] as const)
  return (
    <Line label="Setup" go="Open Setup" onOpen={onOpen} testid="setup-line">
      {!a ? (
        setup.error ? <span className="text-muted-foreground">Unknown</span> : <Loading />
      ) : (
        <span className="flex flex-col gap-1">
          <Facts>
            {seats.length ? (
              seats.map(([step, chain]) => (
                <Fact key={step}>
                  <span className="text-muted-foreground">{STEP[step] ?? step}</span>{" "}
                  <span className="font-medium">{[chain[0]?.model, chain[0]?.effort].filter(Boolean).join(" ")}</span>
                </Fact>
              ))
            ) : (
              <span className="text-muted-foreground">{a.missing ?? a.error ?? "No seats set"}</span>
            )}
          </Facts>
          <span className="text-muted-foreground">
            {factory.repos.length ? `Connects ${factory.repos.join(", ")}` : "Connects no repos yet"}
          </span>
        </span>
      )}
    </Line>
  )
}
